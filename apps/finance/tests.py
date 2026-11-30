from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.models import Expense
from apps.core.test_ops import order, shop
from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, Supplier
from apps.workorders.models import WorkOrderItem

from .models import Cashbox, Entry, Voucher
from .services import default_cashbox, sync_workshop


def bal(qs, field):
    return sum((getattr(e, field) for e in qs), Decimal('0'))


class LedgerTestCase(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.o = order(self.ws, self.c, self.v, status='delivered')
        self.item = WorkOrderItem.objects.create(order=self.o, kind='labor', description='Brakes', quantity=1, unit_price=500)
        self.inv = Invoice.objects.create(workshop=self.ws, order=self.o)
        self.client.login(username='o_A', password='pass123')

    def entries(self, **kw):
        return Entry.objects.filter(workshop=self.ws, **kw)

    def cash(self):
        return default_cashbox(self.ws.pk, 'cash')

    def bank(self):
        return default_cashbox(self.ws.pk, 'bank')


class PostingTests(LedgerTestCase):
    def test_invoice_puts_the_customer_in_debt(self):
        e = self.entries(kind='invoice').get()
        self.assertEqual((e.customer_amount, e.customer_id, e.vehicle_id, e.cash), (500, self.c.pk, self.v.pk, 0))

    def test_cash_payment_hits_cash_box_and_customer_together(self):
        Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        e = self.entries(kind='payment').get()
        self.assertEqual((e.cashbox, e.cash, e.customer_amount), (self.cash(), 200, -200))
        self.assertEqual(bal(self.entries(customer=self.c), 'customer_amount'), 300)

    def test_card_payment_goes_to_the_bank_unless_a_box_is_chosen(self):
        Payment.objects.create(invoice=self.inv, amount=100, method='card')
        self.assertEqual(self.entries(kind='payment').get().cashbox, self.bank())
        Payment.objects.create(invoice=self.inv, amount=50, method='card', cashbox=self.cash())
        self.assertEqual(self.cash().balance, 50)

    def test_expense_leaves_the_chosen_box(self):
        Expense.objects.create(workshop=self.ws, category='rent', amount=300, date=date(2026, 11, 1), cashbox=self.cash())
        self.assertEqual(self.cash().balance, -300)

    def test_received_purchase_order_is_owed_to_the_supplier(self):
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        part = Part.objects.create(workshop=self.ws, name='Pad', quantity=0)
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=sup)
        PurchaseLine.objects.create(po=po, part=part, quantity=4, unit_cost=25)
        self.assertFalse(self.entries(kind='purchase').exists())   # draft orders owe nothing
        po.status, po.received_at = 'received', timezone.now()
        po.save()
        self.assertEqual(bal(self.entries(supplier=sup), 'supplier_amount'), 100)

    def test_sync_is_idempotent(self):
        Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        n = self.entries().count()
        self.assertEqual(sync_workshop(self.ws.pk), 0)
        self.assertEqual(self.entries().count(), n)


class CorrectionTests(LedgerTestCase):
    """Edits, cancellations and deletions never rewrite history: they add a reversal (+ the corrected entry)."""

    def test_editing_a_payment_reverses_then_reposts(self):
        p = Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        p.amount = 150
        p.save()
        rows = list(self.entries(kind='payment').order_by('id').values_list('cash', 'reverses_id'))
        first = self.entries(kind='payment').order_by('id').first()
        self.assertEqual(rows, [(Decimal('200'), None), (Decimal('-200'), first.pk), (Decimal('150'), None)])
        self.assertEqual(self.cash().balance, 150)

    def test_cancelled_payment_keeps_original_and_reversal(self):
        p = Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        r = self.client.post(reverse('invoices:payment_cancel', args=[self.inv.pk, p.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Payment.objects.filter(pk=p.pk).exists())
        self.assertEqual(self.entries(kind='payment').count(), 2)
        self.assertEqual(self.cash().balance, 0)
        self.assertEqual(bal(self.entries(customer=self.c), 'customer_amount'), 500)

    def test_deleted_expense_is_reversed(self):
        e = Expense.objects.create(workshop=self.ws, category='rent', amount=300, date=date(2026, 11, 1))
        self.client.post(reverse('expense_delete', args=[e.pk]))
        self.assertEqual(self.entries(kind='expense').count(), 2)
        self.assertEqual(self.cash().balance, 0)

    def test_line_added_after_invoicing_reposts_the_invoice(self):
        WorkOrderItem.objects.create(order=self.o, kind='part', description='Pads', quantity=1, unit_price=120)
        self.assertEqual(self.entries(kind='invoice').count(), 3)   # original, reversal, corrected
        self.assertEqual(bal(self.entries(customer=self.c), 'customer_amount'), 620)

    def test_discount_change_reposts_the_invoice(self):
        self.inv.discount = 50
        self.inv.save()
        self.assertEqual(bal(self.entries(customer=self.c), 'customer_amount'), 450)

    def test_cancelling_the_order_reverses_its_invoice(self):
        self.o.status = 'cancelled'
        self.o.save()
        self.assertEqual(bal(self.entries(customer=self.c), 'customer_amount'), 0)
        self.assertEqual(self.entries(kind='invoice').count(), 2)

    def test_reversal_is_dated_today_and_original_keeps_its_date(self):
        p = Payment.objects.create(invoice=self.inv, amount=200, method='cash', paid_at=timezone.now() - timedelta(days=40))
        p.delete()
        orig, rev = self.entries(kind='payment').order_by('id')
        self.assertEqual(orig.date, timezone.localdate() - timedelta(days=40))
        self.assertEqual(rev.date, timezone.localdate())

    def test_editing_an_opening_balance_is_reversed_not_overwritten(self):
        box = Cashbox.objects.create(workshop=self.ws, name='Branch', opening_balance=1000)
        box.opening_balance = 800
        box.save()
        self.assertEqual(list(box.entries.order_by('id').values_list('cash', flat=True)), [1000, -1000, 800])


class VoucherTests(LedgerTestCase):
    def post(self, **kw):
        data = {'kind': 'income', 'amount': '100', 'cashbox': self.cash().pk, 'date': '2026-11-10', 'note': 'scrap'}
        data.update(kw)
        return self.client.post(reverse('finance:voucher_add'), data)

    def setUp(self):
        super().setUp()
        self.client.get(reverse('finance:home'))   # creates the default boxes

    def test_transfer_moves_money_between_boxes(self):
        box = self.cash()
        box.opening_balance = 1000
        box.save()   # money cannot leave an empty box
        self.post(kind='transfer', amount='60', to_cashbox=self.bank().pk)
        self.assertEqual((self.cash().balance, self.bank().balance), (940, 60))

    def test_transfer_to_same_box_is_refused(self):
        self.post(kind='transfer', to_cashbox=self.cash().pk)
        self.assertFalse(Voucher.objects.exists())

    def test_supplier_payment_reduces_what_we_owe(self):
        box = self.cash()
        box.opening_balance = 1000
        box.save()   # money cannot leave an empty box
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        from apps.inventory.models import Part, move_stock
        move_stock(Part.objects.create(workshop=self.ws, name='Bought'), 4, 'purchase', unit_cost=10, supplier=sup)   # we owe 40
        self.post(kind='supplier_payment', supplier=sup.pk, amount='40')
        self.assertEqual(bal(self.entries(supplier=sup), 'supplier_amount'), 0)
        self.assertEqual(self.cash().balance, 960)

    def test_cancelled_voucher_is_reversed(self):
        box = self.cash()
        box.opening_balance = 1000
        box.save()   # money cannot leave an empty box
        self.post(kind='owner_out', amount='70')
        v = Voucher.objects.get()
        self.client.post(reverse('finance:voucher_cancel', args=[v.pk]))
        self.assertEqual(self.entries(voucher=v).count(), 2)
        self.assertEqual(self.cash().balance, 1000)
        self.client.post(reverse('finance:voucher_cancel', args=[v.pk]))   # twice changes nothing
        self.assertEqual(self.entries(voucher=v).count(), 2)


class StatementTests(LedgerTestCase):
    def test_customer_statement_shows_correction_trail_and_running_balance(self):
        p = Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        p.amount = 150
        p.save()
        r = self.client.get(reverse('finance:customer', args=[self.c.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['bal'] for row in r.context['rows']], [500, 300, 500, 350])
        self.assertContains(r, 'fin-tag rev')
        self.assertEqual(r.context['closing'], 350)

    def test_opening_balance_carries_entries_before_the_period(self):
        Payment.objects.create(invoice=self.inv, amount=100, method='cash', paid_at=timezone.now() - timedelta(days=60))
        start = (timezone.localdate() - timedelta(days=10)).isoformat()
        r = self.client.get(reverse('finance:cashbox', args=[self.cash().pk]), {'from': start})
        self.assertEqual((r.context['opening'], r.context['closing']), (100, 100))

    def test_vehicle_statement_filters_to_one_car(self):
        r = self.client.get(reverse('finance:customer', args=[self.c.pk]), {'vehicle': self.v.pk})
        self.assertEqual(r.context['vehicle'], self.v)
        self.assertEqual(r.context['closing'], 500)

    def test_pages_render(self):
        for url in (reverse('finance:home'), reverse('finance:entries'), reverse('finance:cashboxes')):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class AccessTests(LedgerTestCase):
    def test_other_workshop_cannot_open_statements(self):
        ws2, _o, c2, _v = shop('B')
        self.assertEqual(self.client.get(reverse('finance:customer', args=[c2.pk])).status_code, 404)
        box = Cashbox.objects.create(workshop=ws2, kind='cash')
        self.assertEqual(self.client.get(reverse('finance:cashbox', args=[box.pk])).status_code, 404)

    def test_finance_is_owner_only(self):
        User.objects.create_user('adv', password='pass123', workshop=self.ws, role='advisor')
        self.client.login(username='adv', password='pass123')
        self.assertEqual(self.client.get(reverse('finance:home')).status_code, 403)
        p = Payment.objects.create(invoice=self.inv, amount=10, method='cash')
        self.assertEqual(self.client.post(reverse('invoices:payment_cancel', args=[self.inv.pk, p.pk])).status_code, 403)

    def test_advisor_can_still_take_payments_into_a_chosen_box(self):
        User.objects.create_user('adv', password='pass123', workshop=self.ws, role='advisor')
        self.client.login(username='adv', password='pass123')
        bank = Cashbox.objects.create(workshop=self.ws, kind='bank')
        self.client.post(reverse('invoices:pay', args=[self.inv.pk]), {'amount': '100', 'method': 'card', 'cashbox': bank.pk})
        self.assertEqual(bank.balance, 100)
        e = self.entries(kind='payment').get()
        self.assertEqual(e.created_by.username, 'adv')


class PackageUndoTests(LedgerTestCase):
    def sell(self, price='300'):
        from apps.customers.models import PackagePurchase, ServicePackage
        pkg = ServicePackage.objects.create(workshop=self.ws, name='5 oil changes', sessions=5, price=300, valid_days=365)
        self.client.post(reverse('customers:package_sell'), {'package': pkg.pk, 'customer': self.c.pk, 'price': price})
        return pkg, PackagePurchase.objects.get()

    def test_unused_sale_can_be_cancelled_and_the_money_reverses(self):
        _pkg, buy = self.sell()
        self.assertEqual(self.cash().balance, 300)
        r = self.client.post(reverse('customers:package_cancel', args=[buy.pk]))
        self.assertEqual(r.status_code, 302)
        from apps.customers.models import PackagePurchase
        self.assertFalse(PackagePurchase.objects.exists())
        self.assertEqual(self.cash().balance, 0)
        self.assertEqual(self.entries(kind='package').count(), 2)   # sale and its reversal stay on the statement

    def test_a_used_package_cannot_be_cancelled(self):
        from apps.customers.models import PackagePurchase
        _pkg, buy = self.sell()
        PackagePurchase.objects.filter(pk=buy.pk).update(remaining=4)
        self.client.post(reverse('customers:package_cancel', args=[buy.pk]))
        self.assertTrue(PackagePurchase.objects.filter(pk=buy.pk).exists())
        self.assertEqual(self.cash().balance, 300)

    def test_other_workshops_sale_is_404(self):
        from apps.customers.models import PackagePurchase, ServicePackage
        ws2, _o, c2, _v = shop('B')
        pkg2 = ServicePackage.objects.create(workshop=ws2, name='x', sessions=2, price=50, valid_days=30)
        buy2 = PackagePurchase.objects.create(workshop=ws2, customer=c2, package=pkg2, remaining=2, price_paid=50,
                                              expires_on=timezone.localdate())
        self.assertEqual(self.client.post(reverse('customers:package_cancel', args=[buy2.pk])).status_code, 404)


class AuditBooksTests(LedgerTestCase):
    def audit(self):
        from apps.finance.management.commands.audit_books import audit
        return audit(self.ws)

    def test_a_consistent_workshop_has_no_problems(self):
        from apps.inventory.models import Part, move_stock
        from apps.payroll import services as pay
        from apps.payroll.models import Employee
        Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        Expense.objects.create(workshop=self.ws, category='rent', amount=50, date=timezone.localdate())
        part = Part.objects.create(workshop=self.ws, name='P', quantity=0)
        move_stock(part, 5, 'purchase', unit_cost=3, cashbox=self.cash())
        emp = Employee.objects.create(workshop=self.ws, name='E', rate=10)
        pay.create_advance(self.ws, self.owner, emp, 20, timezone.localdate(), self.cash())
        self.assertEqual(self.audit(), ([], []))

    def test_it_is_read_only(self):
        Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        before = Entry.objects.count()
        Entry.objects.filter(kind='payment').delete()   # a payment whose entry went missing
        problems, _w = self.audit()
        self.assertTrue(any('ledger' in p for p in problems))
        self.assertEqual(Entry.objects.filter(kind='payment').count(), 0)   # the audit did not repair it
        self.assertLess(Entry.objects.count(), before)

    def test_customer_balance_drift_is_reported(self):
        Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        Entry.objects.filter(kind='payment').update(customer_amount=-150)   # tampered in place
        problems, _w = self.audit()
        self.assertTrue(any(p.startswith('customers:') for p in problems), problems)

    def test_stock_quantity_not_explained_by_movements_is_reported(self):
        from apps.inventory.models import Part
        p = Part.objects.create(workshop=self.ws, name='Oil', quantity=0)
        Part.objects.filter(pk=p.pk).update(quantity=9)   # typed over, no movement
        problems, _w = self.audit()
        self.assertTrue(any(x.startswith('stock:') and 'Oil' in x for x in problems), problems)

    def test_staff_balance_drift_is_reported(self):
        from apps.payroll import services as pay
        from apps.payroll.models import Employee
        emp = Employee.objects.create(workshop=self.ws, name='E', rate=10)
        pay.create_advance(self.ws, self.owner, emp, 20, timezone.localdate(), self.cash())
        Entry.objects.filter(kind='advance').update(employee_amount=-5)
        problems, _w = self.audit()
        self.assertTrue(any(x.startswith('staff:') for x in problems), problems)

    def test_delivered_order_whose_parts_never_left_stock_is_a_warning_not_a_failure(self):
        from apps.inventory.models import Part
        from apps.inventory.models import move_stock
        part = Part.objects.create(workshop=self.ws, name='Filter', quantity=0)
        move_stock(part, 3, 'opening')
        WorkOrderItem.objects.create(order=self.o, kind='part', description='Filter', quantity=1, unit_price=5, part=part)
        type(self.o).objects.filter(pk=self.o.pk).update(status='delivered', stock_deducted=False)
        problems, warnings = self.audit()
        self.assertEqual((problems, len(warnings)), ([], 1))

    def test_command_exits_non_zero_on_problems(self):
        import io
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from apps.inventory.models import Part
        call_command('audit_books', workshop=self.ws.pk, stdout=io.StringIO())   # clean: no error
        Part.objects.filter(pk=Part.objects.create(workshop=self.ws, name='X', quantity=0).pk).update(quantity=4)
        with self.assertRaises(CommandError):
            call_command('audit_books', workshop=self.ws.pk, stdout=io.StringIO())
