"""The owner's money, stock and permission rules (2026-11-30 review), each as a test that fails if the rule is lost."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import LoginFailure, User
from apps.billing.models import Invoice, Payment
from apps.core.models import ActivityLog, Expense
from apps.customers.models import PackagePurchase, ServicePackage
from apps.finance.management.commands.audit_books import audit
from apps.finance.models import Cashbox, Entry, Voucher
from apps.finance.services import default_cashbox
from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, Supplier, move_stock
from apps.payroll.models import Employee, Payslip
from apps.workorders.models import WorkOrder, WorkOrderItem
from apps.workorders.tests import make_shop
from apps.workorders.models import OrderTechnician


def team(order):
    return list(order.assignments.values_list('user_id', flat=True))


class Rules(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.c.name, self.c.phone = 'زبون-سري-النسر', '55987654'
        self.c.save()
        self.desk = User.objects.create_user('desk', password='pass123', workshop=self.ws, role='advisor')
        self.tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.box = default_cashbox(self.ws.pk, 'cash')
        self.bank = default_cashbox(self.ws.pk, 'bank')
        self.today = timezone.localdate()
        self.as_('u_A')

    def as_(self, name):
        self.client.login(username=name, password='pass123')

    def post(self, url_name, args=(), /, **data):
        return self.client.post(reverse(url_name, args=list(args)), data)

    def fund(self, amount=1000):
        self.box.opening_balance = amount
        self.box.save()

    def order(self, status='received', price=800, technician=None, **kw):
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x', status=status, **kw)
        if technician:
            OrderTechnician.objects.create(order=o, user=technician)
        WorkOrderItem.objects.create(order=o, kind='labor', description='Job', quantity=1, unit_price=price)
        return o

    def status(self, o, new, **extra):
        self.post('orders:set_status', [o.pk], status=new, **extra)
        o.refresh_from_db()
        return o.status

    # ── the life of an order ───────────────────────────────────────
    def test_order_page_opens_after_the_customer_rejects_the_quote(self):
        o = self.order('quoted', technician=self.tech)
        self.client.logout()
        self.client.post(reverse('track', args=[o.token]), {'action': 'reject', 'why': 'غالي'})
        self.assertTrue(o.notes.filter(user=None).exists())               # the note has no staff author
        self.assertContains(self.client.get(reverse('track', args=[o.token])), 'وصل ردك')   # the customer is answered
        for name in ('u_A', 'tech'):
            self.as_(name)
            self.assertContains(self.client.get(reverse('orders:detail', args=[o.pk])), 'غالي', msg_prefix=name)

    def test_no_work_or_delivery_before_approval_and_approval_is_recorded(self):
        o = self.order()
        for jump in ('in_progress', 'ready', 'delivered'):
            self.assertEqual(self.status(o, jump), 'received', jump)
        self.assertEqual(self.status(o, 'approved'), 'approved')
        self.assertEqual((o.approved_total, bool(o.approved_at), o.approved_by), (800, True, self.owner.display_name()))
        self.assertEqual(self.status(o, 'received'), 'received')          # before invoice: allowed, approval void
        self.assertIsNone(o.approved_total)

    def test_no_invoice_before_approval(self):
        o = self.order()
        self.post('invoices:create', [o.pk])
        self.assertFalse(Invoice.objects.exists())

    def test_delivered_never_goes_back_and_only_the_owner_cancels_it(self):
        o = self.order('approved')
        self.status(o, 'delivered')
        for back in ('received', 'quoted', 'approved', 'in_progress', 'ready'):
            self.assertEqual(self.status(o, back), 'delivered', back)
        self.as_('desk')
        self.assertEqual(self.status(o, 'cancelled', reason='mistake'), 'delivered')
        self.as_('u_A')
        self.assertEqual(self.status(o, 'cancelled'), 'delivered')        # a reason is required
        self.assertEqual(self.status(o, 'cancelled', reason='mistake'), 'cancelled')
        self.assertEqual(self.status(o, 'received'), 'cancelled')

    def test_customer_approval_rejection_and_a_quote_that_changed(self):
        o = self.order('quoted')
        self.client.logout()
        url = reverse('track', args=[o.token])
        self.client.post(url, {'action': 'approve', 'total': '500.00'})   # he saw another price
        o.refresh_from_db()
        self.assertEqual(o.status, 'quoted')
        self.client.post(url, {'action': 'approve', 'total': '800.00'})
        o.refresh_from_db()
        self.assertEqual((o.status, o.approved_by, o.approved_total), ('approved', 'customer', 800))
        self.assertTrue(ActivityLog.objects.filter(action='customer_approved', target=f'#{o.number}').exists())
        o2 = self.order('quoted')
        self.client.post(reverse('track', args=[o2.token]), {'action': 'reject', 'why': 'غالي'})
        o2.refresh_from_db()
        self.assertEqual(o2.status, 'received')
        self.assertIn('غالي', o2.notes.get().text)

    # ── money ──────────────────────────────────────────────────────
    def test_money_never_leaves_an_empty_box(self):
        self.fund(100)
        self.post('expenses', category='rent', amount='101', date=str(self.today), cashbox=self.box.pk)
        self.post('finance:voucher_add', kind='owner_out', amount='500', cashbox=self.box.pk, date=str(self.today))
        emp = Employee.objects.create(workshop=self.ws, name='E', rate=1000)
        self.post('payroll:advances', employee=emp.pk, amount='500', cashbox=self.box.pk, date=str(self.today))
        self.assertEqual(self.box.balance, 100)
        self.assertEqual((Expense.objects.count(), Voucher.objects.count()), (0, 0))
        self.post('expenses', category='rent', amount='100', date=str(self.today), cashbox=self.box.pk)
        self.assertEqual(self.box.balance, 0)

    def test_supplier_is_never_over_paid(self):
        self.fund()
        sup = Supplier.objects.create(workshop=self.ws, name='S')
        move_stock(Part.objects.create(workshop=self.ws, name='P'), 4, 'purchase', unit_cost=10, supplier=sup)
        data = dict(kind='supplier_payment', supplier=sup.pk, cashbox=self.box.pk, date=str(self.today))
        self.post('finance:voucher_add', amount='41', **data)
        self.assertFalse(Voucher.objects.exists())
        self.post('finance:voucher_add', amount='40', **data)
        self.assertEqual(Voucher.objects.count(), 1)

    def test_refund_then_cancel(self):
        o = self.order('approved')
        self.post('invoices:create', [o.pk])
        inv = Invoice.objects.get()
        self.post('invoices:pay', [inv.pk], amount='800', method='cash')
        self.assertEqual(self.status(o, 'cancelled', reason='customer left'), 'approved')
        self.as_('desk')
        self.assertEqual(self.post('invoices:refund', [inv.pk], amount='800', cashbox=self.box.pk).status_code, 403)
        self.as_('u_A')
        self.post('invoices:refund', [inv.pk], amount='801', cashbox=self.box.pk)
        self.post('invoices:refund', [inv.pk], amount='800', cashbox=self.box.pk)
        self.assertEqual((inv.paid, self.box.balance), (0, 0))
        self.assertEqual(self.status(o, 'cancelled', reason='customer left'), 'cancelled')
        self.assertEqual(Entry.objects.filter(kind='refund').count(), 1)
        self.assertEqual(audit(self.ws), ([], []))

    def test_card_money_goes_to_a_bank_account_and_bad_amounts_say_so(self):
        o = self.order('approved')
        self.post('invoices:create', [o.pk])
        inv = Invoice.objects.get()
        self.post('invoices:pay', [inv.pk], amount='10', method='card', cashbox=self.box.pk)
        for bad in ('abc', 'NaN', 'Infinity', '0.001', '99999999999'):
            r = self.client.post(reverse('invoices:pay', args=[inv.pk]), {'amount': bad, 'method': 'cash'}, follow=True)
            self.assertEqual(r.status_code, 200, bad)
            self.assertTrue(list(r.context['messages']), bad)
        self.assertFalse(Payment.objects.exists())

    def test_no_future_dates_and_no_server_errors_on_nonsense(self):
        self.fund()
        later = str(self.today + timedelta(days=1))
        emp = Employee.objects.create(workshop=self.ws, name='E', rate=1000)
        self.post('expenses', category='rent', amount='5', date=later, cashbox=self.box.pk)
        self.post('finance:voucher_add', kind='income', amount='5', cashbox=self.box.pk, date=later)
        self.post('payroll:advances', employee=emp.pk, amount='5', cashbox=self.box.pk, date=later)
        self.assertEqual((Expense.objects.count(), Voucher.objects.count(), emp.advances.count()), (0, 0, 0))
        part = Part.objects.create(workshop=self.ws, name='P')
        for bad in ('NaN', 'inf', 'Infinity', '1e20', '99999999999', 'abc', '-1', '0.001', ''):
            for name, args, data in (
                    ('expenses', (), {'category': 'rent', 'amount': bad, 'date': str(self.today)}),
                    ('finance:voucher_add', (), {'kind': 'income', 'amount': bad, 'cashbox': self.box.pk, 'date': str(self.today)}),
                    ('finance:cashboxes', (), {'name': 'n', 'kind': 'cash', 'opening_balance': bad or '-1'}),
                    ('payroll:advances', (), {'employee': emp.pk, 'amount': bad, 'cashbox': self.box.pk, 'date': str(self.today)}),
                    ('inventory:move', (), {'kind': 'purchase', 'part': part.pk, 'quantity': bad, 'unit_cost': '1', 'cashbox': self.box.pk}),
                    ('payroll:payslip_new', (), {'employee': emp.pk, 'from': '2026-01-01', 'to': '2026-01-31', 'base': bad or '-1', 'cashbox': self.box.pk})):
                r = self.post(name, args, **data)
                self.assertLess(r.status_code, 500, f'{name} {bad!r}')
        self.assertEqual((Expense.objects.count(), Voucher.objects.count(), emp.advances.count(), Payslip.objects.count()), (0, 0, 0, 0))

    def test_basic_pay_is_never_paid_twice_for_one_period(self):
        self.fund(10000)
        emp = Employee.objects.create(workshop=self.ws, name='E', rate=1000)
        data = {'employee': emp.pk, 'from': '2026-10-01', 'to': '2026-10-31', 'base': '1000', 'cashbox': self.box.pk}
        self.post('payroll:payslip_new', **data)
        self.post('payroll:payslip_new', **data)
        self.post('payroll:payslip_new', **dict(data, **{'from': '2026-10-15', 'to': '2026-11-14'}))
        self.assertEqual(Payslip.objects.count(), 1)
        self.post('payroll:payslip_new', **dict(data, base='0'))           # bonuses or advances only
        self.assertEqual(Payslip.objects.count(), 2)

    def test_cash_box_rules(self):
        self.fund(100)
        self.post('expenses', category='rent', amount='10', date=str(self.today), cashbox=self.box.pk)
        base = {'pk': self.box.pk, 'name': '', 'kind': 'cash', 'opening_balance': '100', 'is_active': 'on'}
        for change in ({'kind': 'bank'}, {'opening_balance': '5000'}, {'is_active': 'off'}):
            self.post('finance:cashboxes', **dict(base, **change))
            self.box.refresh_from_db()
            self.assertEqual((self.box.kind, self.box.opening_balance, self.box.is_active), ('cash', 100, True), change)

    def test_redirects_stay_inside_the_site(self):
        r = self.post('finance:voucher_add', kind='income', amount='5', cashbox=self.box.pk, date=str(self.today), next='https://evil.example/x')
        self.assertEqual(r['Location'], reverse('finance:home'))
        r = self.post('finance:voucher_add', kind='income', amount='5', cashbox=self.box.pk, date=str(self.today), next='//evil.example/x')
        self.assertEqual(r['Location'], reverse('finance:home'))

    # ── stock ──────────────────────────────────────────────────────
    def test_stock_never_goes_below_zero(self):
        part = Part.objects.create(workshop=self.ws, name='P', quantity=1)
        o = self.order('ready')
        WorkOrderItem.objects.create(order=o, kind='part', part=part, description='P', quantity=5, unit_price=1)
        self.assertEqual(self.status(o, 'delivered'), 'ready')            # the whole delivery is refused
        part.refresh_from_db()
        self.assertEqual((part.quantity, o.stock_deducted, part.movements.count()), (1, False, 0))

    def test_part_values_and_average_cost_are_protected(self):
        data = {'name': 'P', 'unit': 'pc', 'quantity': '-5', 'min_quantity': '1', 'cost': '10', 'price': '20'}
        for bad in ({}, {'quantity': '5', 'cost': '-1'}, {'quantity': '5', 'price': '-1'}):
            self.post('inventory:create', **dict(data, **bad))
        self.assertFalse(Part.objects.exists())
        self.post('inventory:create', **dict(data, quantity='5'))
        self.post('inventory:create', **dict(data, quantity='5'))          # same name
        part = Part.objects.get()
        self.post('inventory:edit', [part.pk], name='P', unit='pc', min_quantity='1', cost='999', price='20')
        part.refresh_from_db()
        self.assertEqual(part.cost, 10)

    def test_cancelling_a_refund_never_leaves_more_paid_than_the_invoice(self):
        self.fund(1000)
        o = self.order('approved', price=600)
        self.post('invoices:create', [o.pk])
        inv = Invoice.objects.get(order=o)
        self.post('invoices:pay', [inv.pk], amount='600', method='cash')
        self.post('invoices:refund', [inv.pk], amount='200', cashbox=self.box.pk)
        item = o.items.get()
        self.post('invoices:edit', [inv.pk], **{f'q_{item.pk}': '1', f'p_{item.pk}': '400', 'discount': '0', 'reason': 'agreed price',
                                                'new-kind': 'labor', 'new-quantity': '1', 'new-unit_price': ''})
        inv = Invoice.objects.get(pk=inv.pk)
        self.assertEqual((inv.total, inv.paid), (400, 400))
        refund = inv.payments.get(amount__lt=0)
        self.post('invoices:payment_cancel', [inv.pk, refund.pk])        # would leave 600 paid on 400
        inv = Invoice.objects.get(pk=inv.pk)
        self.assertEqual((inv.total, inv.paid), (400, 400))
        self.assertEqual(audit(self.ws)[0], [])

    def test_a_booking_from_another_phone_is_flagged_to_the_staff(self):
        from django.core.cache import cache
        from apps.customers.models import BookingRequest
        self.ws.public_enabled, self.ws.slug = True, 'shop-a'
        self.ws.save()
        self.client.logout()
        day = (self.today + timedelta(days=2)).isoformat()
        for phone, plate in (('+974 5598 7654', self.v.plate), ('55111222', self.v.plate), ('55333444', 'NEW-1')):
            cache.clear()
            self.client.post(reverse('workshop_page', args=['shop-a']), {'name': 'Visitor', 'phone': phone, 'plate': plate, 'preferred_date': day})
        flags = list(BookingRequest.objects.order_by('pk').values_list('phone_differs', flat=True))
        self.assertEqual(flags, [False, True, False])       # same number written differently, another number, a new car
        self.as_('desk')
        self.assertContains(self.client.get(reverse('customers:bookings')), 'يختلف عن رقم صاحب السيارة', count=1)

    def test_free_goods_are_accepted_and_lower_the_average_cost(self):
        part = Part.objects.create(workshop=self.ws, name='P', cost=20)
        move_stock(part, 10, 'opening', unit_cost=20)
        sup = Supplier.objects.create(workshop=self.ws, name='S')
        self.post('inventory:move', kind='purchase', part=part.pk, quantity='10', unit_cost='0', supplier=sup.pk)
        part.refresh_from_db()
        self.assertEqual((part.quantity, part.cost), (20, 10))               # 10 at 20 and 10 free
        self.assertFalse(Entry.objects.filter(supplier=sup).exclude(supplier_amount=0).exists())   # nothing is owed
        self.assertEqual(audit(self.ws)[0], [])
        self.post('inventory:move', kind='purchase', part=part.pk, quantity='5', unit_cost='', supplier=sup.pk)   # blank = the current cost
        part.refresh_from_db()
        self.assertEqual(part.cost, 10)

    def test_negative_and_zero_quote_lines_are_refused(self):
        o = self.order()
        for q, price in (('-1', '100'), ('0', '100'), ('1', '-100'), ('1', 'NaN')):
            self.post('orders:item_add', [o.pk], kind='labor', description='bad', quantity=q, unit_price=price)
        self.assertEqual(o.items.count(), 1)

    def test_purchase_order_needs_a_supplier(self):
        part = Part.objects.create(workshop=self.ws, name='P')
        po = PurchaseOrder.objects.create(workshop=self.ws, status='draft')
        PurchaseLine.objects.create(po=po, part=part, quantity=4, unit_cost=5)
        for action in ('send', 'receive'):
            self.post('inventory:po_update', [po.pk], action=action)
        po.refresh_from_db()
        part.refresh_from_db()
        self.assertEqual((po.status, part.quantity), ('draft', 0))

    def test_audit_sees_an_order_whose_stock_does_not_match(self):
        part = Part.objects.create(workshop=self.ws, name='P')
        move_stock(part, 10, 'opening', unit_cost=1)
        o = self.order('ready')
        line = WorkOrderItem.objects.create(order=o, kind='part', part=part, description='P', quantity=2, unit_price=1)
        self.status(o, 'delivered')
        self.assertEqual(audit(self.ws)[0], [])
        line.delete()                                                       # behind the screens' back
        self.assertTrue(any('order stock' in p for p in audit(self.ws)[0]))

    # ── who may do what ────────────────────────────────────────────
    def test_technician_executes_only_their_own_job_and_sees_no_money(self):
        mine, other = self.order('approved', price=987, technician=self.tech), self.order('approved')
        self.as_('tech')
        page = self.client.get(reverse('orders:detail', args=[mine.pk]))
        for secret in ('987', self.c.phone, self.c.name):
            self.assertNotContains(page, secret)
        self.assertEqual(self.client.get(reverse('orders:detail', args=[other.pk])).status_code, 404)
        for name, args in (('orders:item_add', [mine.pk]), ('orders:item_delete', [mine.pk, mine.items.get().pk]),
                           ('orders:extra_add', [mine.pk]), ('orders:save_zones', [mine.pk])):
            self.assertEqual(self.post(name, args).status_code, 403, name)
        for refused in ('cancelled', 'delivered', 'received', 'ready'):
            self.assertEqual(self.status(mine, refused), 'approved', refused)
        self.assertEqual(self.status(mine, 'in_progress'), 'in_progress')
        self.assertEqual(self.status(mine, 'ready'), 'ready')
        self.assertNotContains(self.client.get(reverse('dashboard')), self.c.name)
        self.assertNotContains(self.client.get(reverse('orders:bays')), self.c.name)

    def test_office_staff_cannot_change_prices(self):
        o = self.order('approved')
        self.post('invoices:create', [o.pk])
        inv = Invoice.objects.get()
        pkg = ServicePackage.objects.create(workshop=self.ws, name='W', price=200, sessions=3, valid_days=30)
        self.as_('desk')
        self.assertEqual(self.post('invoices:edit', [inv.pk], discount='799', reason='gift').status_code, 403)
        self.assertEqual(self.post('customers:packages', name='free', price='0', sessions='9').status_code, 403)
        self.post('customers:package_sell', package=pkg.pk, customer=self.c.pk, price='0')
        buy = PackagePurchase.objects.get()
        self.assertEqual(buy.price_paid, 200)
        self.assertEqual(self.post('customers:package_cancel', [buy.pk]).status_code, 403)

    def test_cancelling_an_order_gives_the_package_visit_back(self):
        pkg = ServicePackage.objects.create(workshop=self.ws, name='W', price=200, sessions=3, valid_days=30)
        self.post('customers:package_sell', package=pkg.pk, customer=self.c.pk)
        buy = PackagePurchase.objects.get()
        o = self.order()
        self.post('orders:use_package', [o.pk, buy.pk])
        buy.refresh_from_db()
        self.assertEqual(buy.remaining, 2)
        self.status(o, 'cancelled')
        buy.refresh_from_db()
        self.assertEqual(buy.remaining, 3)

    def test_deleting_a_technician_frees_their_open_jobs(self):
        emp = Employee.objects.create(workshop=self.ws, name='T', user=self.tech)
        open_job, done = self.order('approved', technician=self.tech), self.order('delivered', technician=self.tech)
        self.post('payroll:employee_delete', [emp.pk])
        open_job.refresh_from_db()
        done.refresh_from_db()
        self.assertEqual((team(open_job), team(done)), ([], [self.tech.pk]))

    def test_password_guessing_is_slowed_down(self):
        self.client.logout()
        for i in range(5):
            self.client.post(reverse('login'), {'username': 'u_A', 'password': f'wrong{i}'})
        r = self.client.post(reverse('login'), {'username': 'u_A', 'password': 'pass123'})
        self.assertContains(r, 'محاولات خاطئة كثيرة')
        LoginFailure.objects.all().delete()
        self.assertEqual(self.client.post(reverse('login'), {'username': 'u_A', 'password': 'pass123'}).status_code, 302)

    # ── numbers agree across screens ───────────────────────────────
    def test_reports_and_accounts_agree_after_deleting_an_old_expense(self):
        self.fund(5000)
        last = self.today.replace(day=1) - timedelta(days=3)
        self.post('expenses', category='rent', amount='800', date=str(last), cashbox=self.box.pk)
        self.post('expense_delete', [Expense.objects.get().pk])
        for month in (last, self.today):
            q = {'month': month.strftime('%Y-%m')}
            report = self.client.get(reverse('reports:overview'), q).context['expenses']
            flow = self.client.get(reverse('finance:home'), q).context['by_cat']
            self.assertEqual(report, sum((v for _l, v in flow), Decimal('0')), month)
        self.assertEqual(self.client.get(reverse('reports:overview'), {'month': last.strftime('%Y-%m')}).context['expenses'], 800)

    def test_damaged_stock_lowers_the_net_profit(self):
        part = Part.objects.create(workshop=self.ws, name='P')
        move_stock(part, 10, 'opening', unit_cost=250)
        before = self.client.get(reverse('reports:overview')).context['net']
        self.post('inventory:move', kind='damage', part=part.pk, quantity='2')
        ctx = self.client.get(reverse('reports:overview')).context
        self.assertEqual((ctx['losses'], before - ctx['net']), (500, 500))

    def test_one_customer_per_phone_and_one_car_per_plate(self):
        from apps.customers.models import Customer, Vehicle
        n = Customer.objects.count()
        self.post('customers:create', name='copy', phone=self.c.phone)
        self.assertEqual(Customer.objects.count(), n)
        self.post('customers:vehicle_create', [self.c.pk], plate=self.v.plate, make='x', model='y')
        self.assertEqual(Vehicle.objects.filter(workshop=self.ws, plate=self.v.plate).count(), 1)

    def test_mistaken_entries_can_be_deleted_only_while_unused(self):
        from apps.customers.models import Customer
        used = self.order()
        self.post('customers:customer_delete', [self.c.pk])
        self.assertTrue(Customer.objects.filter(pk=self.c.pk).exists() and used)
        wrong = Customer.objects.create(workshop=self.ws, name='wrong', phone='1000001')
        self.as_('desk')
        self.assertEqual(self.post('customers:customer_delete', [wrong.pk]).status_code, 403)
        self.as_('u_A')
        self.post('customers:customer_delete', [wrong.pk])
        self.assertFalse(Customer.objects.filter(pk=wrong.pk).exists())
        part = Part.objects.create(workshop=self.ws, name='typo')
        move_stock(part, 2, 'opening', unit_cost=1)
        self.post('inventory:delete', [part.pk])
        self.assertFalse(Part.objects.filter(pk=part.pk).exists())
        sold = Part.objects.create(workshop=self.ws, name='sold')
        move_stock(sold, 2, 'damage' if False else 'purchase', unit_cost=1)
        self.post('inventory:delete', [sold.pk])
        self.assertTrue(Part.objects.filter(pk=sold.pk).exists())

    def test_the_nightly_backup_clears_old_form_keys_and_wrong_passwords(self):
        import tempfile
        from django.core.management import call_command
        from apps.core.models import FormToken
        old, new = FormToken.objects.create(key='old'), FormToken.objects.create(key='new')
        FormToken.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=31))
        stale = LoginFailure.objects.create(username='u', ip='1')
        LoginFailure.objects.filter(pk=stale.pk).update(at=timezone.now() - timedelta(days=8))
        with tempfile.TemporaryDirectory() as folder:
            call_command('backup', dir=folder, no_media=True, stdout=__import__('io').StringIO())
        self.assertEqual(list(FormToken.objects.values_list('key', flat=True)), [new.key])
        self.assertFalse(LoginFailure.objects.exists())

    def test_logs_and_messages_read_as_words(self):
        o = self.order()
        self.status(o, 'quoted')
        for name in ('activity', 'notifications'):
            html = self.client.get(reverse(name)).content.decode()
            for code in ('order_status', 'status:quoted', 'received → quoted'):
                self.assertNotIn(code, html, f'{name}: {code}')

    def test_activity_details_carry_no_stored_codes(self):
        from apps.core.templatetags.words import plain_detail
        for action, stored, code in (('payment_add', '300.00 (cash)', 'cash'), ('invoice_create', 'order #40', 'order'),
                                     ('po_receive', '2 lines · partial', 'partial'), ('signature', 'in', 'in'), ('team_add', 'technician', 'technician'),
                                     ('roadside_status', '12345 → towed', 'towed'), ('valet_status', '12345 → on_way', 'on_way'),
                                     ('claim_update', 'Insurer → submitted', 'submitted')):
            self.assertNotIn(code, plain_detail(stored, action), action)
        self.assertEqual(plain_detail('a note about cash', 'order_note'), 'a note about cash')   # typed text is left alone
