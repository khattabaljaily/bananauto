"""Stock trail, vehicle history, mileage reminders, bilingual invoice, dashboard KPIs and English-UI completeness."""
import re
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.models import Workshop
from apps.customers.models import BookingRequest, Customer, Vehicle
from apps.inventory.models import Part, StockMovement
from apps.workorders.models import WorkOrder, WorkOrderItem


def shop(name, **kw):
    """A workshop with English-only data so any Arabic on an English page is a missed translation."""
    ws = Workshop.objects.create(name=f'Shop {name}', **kw)
    owner = User.objects.create_user(f'o_{name}', password='pass123', workshop=ws)
    c = Customer.objects.create(workshop=ws, name='John Smith', phone='55512345')
    v = Vehicle.objects.create(workshop=ws, customer=c, plate='4821', make='Toyota', model='Camry', year=2020)
    return ws, owner, c, v


def order(ws, c, v, status='received', odometer=None, **kw):
    return WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='Noise', status=status,
                                    odometer=odometer, **kw)


class StockTrailTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.part = Part.objects.create(workshop=self.ws, name='Oil filter', quantity=5, min_quantity=2, cost=10, price=25)
        self.client.login(username='o_A', password='pass123')

    def test_manual_movements_are_logged_with_reason_and_balance(self):
        from apps.inventory.models import Supplier
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        self.client.post(reverse('inventory:move'), {'kind': 'purchase', 'part': self.part.pk, 'quantity': '10', 'unit_cost': '10', 'supplier': sup.pk})
        self.client.post(reverse('inventory:move'), {'kind': 'damage', 'part': self.part.pk, 'quantity': '3', 'note': 'dropped'})
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, Decimal('12'))
        moves = list(self.part.movements.order_by('id').values_list('reason', 'delta', 'balance_after'))
        self.assertEqual(moves, [('purchase', Decimal('10'), Decimal('15')), ('damage', Decimal('-3'), Decimal('12'))])

    def test_zero_or_invalid_movement_logs_nothing(self):
        for q in ('0', '-2', 'abc', ''):
            self.client.post(reverse('inventory:move'), {'kind': 'damage', 'part': self.part.pk, 'quantity': q})
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_edit_form_can_no_longer_change_the_quantity(self):
        self.client.post(reverse('inventory:edit', args=[self.part.pk]), {
            'name': 'Oil filter 2', 'sku': '', 'unit': 'pc', 'quantity': '99', 'min_quantity': '2', 'cost': '10', 'price': '25'})
        self.part.refresh_from_db()
        self.assertEqual((self.part.name, self.part.quantity), ('Oil filter 2', Decimal('5')))
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_new_part_with_a_starting_quantity_gets_an_opening_movement(self):
        self.client.post(reverse('inventory:create'), {
            'name': 'Wipers', 'sku': '', 'unit': 'set', 'quantity': '6', 'min_quantity': '2', 'cost': '8', 'price': '20'})
        p = Part.objects.get(name='Wipers')
        m = p.movements.get()
        self.assertEqual((p.quantity, m.reason, m.delta, m.balance_after, m.unit_cost), (6, 'opening', 6, 6, 8))

    def test_delivery_deducts_once_and_links_the_order(self):
        o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=o, kind='part', description='Oil filter', quantity=2, unit_price=25, part=self.part)
        for _ in range(2):  # re-delivering must not deduct twice
            self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'delivered'})
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, Decimal('3'))
        m = StockMovement.objects.get()
        self.assertEqual((m.reason, m.delta, m.order_id), ('order', Decimal('-2'), o.pk))

    def test_warns_when_quote_needs_more_than_in_stock(self):
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        o = order(self.ws, self.c, self.v)
        r = self.client.post(reverse('orders:item_add', args=[o.pk]),
                             {'kind': 'part', 'part': self.part.pk, 'quantity': '9', 'unit_price': '25'}, follow=True)
        self.assertContains(r, 'only 5')
        self.assertEqual(o.items.count(), 1)  # a warning, not a block

    def test_history_page_and_isolation(self):
        self.client.post(reverse('inventory:move'), {'kind': 'damage', 'part': self.part.pk, 'quantity': '1'})
        self.assertContains(self.client.get(reverse('inventory:history', args=[self.part.pk])), 'Oil filter')
        ws2, _, _, _ = shop('B')
        other = Part.objects.create(workshop=ws2, name='Secret', quantity=1)
        self.assertEqual(self.client.get(reverse('inventory:history', args=[other.pk])).status_code, 404)

    def test_low_stock_badge_in_menu(self):
        Part.objects.filter(pk=self.part.pk).update(quantity=1)
        self.assertEqual(self.client.get(reverse('inventory:list')).context['nav_low_stock'], 1)


class VehicleHistoryTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.client.login(username='o_A', password='pass123')

    def test_history_totals_and_cancelled_excluded(self):
        o = order(self.ws, self.c, self.v, status='delivered', odometer=41000)
        WorkOrderItem.objects.create(order=o, kind='part', description='Brake pads', quantity=2, unit_price=75)
        WorkOrderItem.objects.create(order=o, kind='labor', description='Fitting', quantity=1, unit_price=50)
        Invoice.objects.create(workshop=self.ws, order=o, discount=20)
        order(self.ws, self.c, self.v, status='cancelled', odometer=99999)
        r = self.client.get(reverse('customers:vehicle_detail', args=[self.v.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.context['visits'], r.context['spent'], r.context['last_km']), (1, Decimal('180'), 41000))
        self.assertEqual(r.context['top_parts'], [('Brake pads', Decimal('2'))])

    def test_empty_history_renders(self):
        self.assertEqual(self.client.get(reverse('customers:vehicle_detail', args=[self.v.pk])).status_code, 200)

    def test_other_workshop_and_technician_blocked(self):
        ws2, _, _, v2 = shop('B')
        self.assertEqual(self.client.get(reverse('customers:vehicle_detail', args=[v2.pk])).status_code, 404)
        User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.client.get(reverse('customers:vehicle_detail', args=[self.v.pk])).status_code, 403)

    def test_cancelled_order_page_renders(self):  # used to raise KeyError (no WhatsApp text for 'cancelled')
        o = order(self.ws, self.c, self.v, status='cancelled')
        self.assertEqual(self.client.get(reverse('orders:detail', args=[o.pk])).status_code, 200)


class ReminderTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.today = timezone.localdate()
        self.client.login(username='o_A', password='pass123')

    def rows(self):
        return [r['v'].pk for r in self.client.get(reverse('customers:reminders')).context['rows']]

    def test_due_by_date_soon_overdue_but_not_far(self):
        far = Vehicle.objects.create(workshop=self.ws, customer=self.c, plate='9', next_service_date=self.today + timedelta(days=90))
        Vehicle.objects.filter(pk=self.v.pk).update(next_service_date=self.today + timedelta(days=10))
        self.assertEqual(self.rows(), [self.v.pk])
        Vehicle.objects.filter(pk=self.v.pk).update(next_service_date=self.today - timedelta(days=5))
        r = self.client.get(reverse('customers:reminders')).context['rows']
        self.assertTrue(r[0]['overdue'])
        self.assertNotIn(far.pk, self.rows())

    def test_due_by_mileage_even_when_date_is_far(self):
        Vehicle.objects.filter(pk=self.v.pk).update(next_service_km=50000, next_service_date=self.today + timedelta(days=150))
        order(self.ws, self.c, self.v, status='delivered', odometer=49700)
        row = self.client.get(reverse('customers:reminders')).context['rows'][0]
        self.assertEqual(row['v'].pk, self.v.pk)
        self.assertTrue(row['by_km'])

    def test_far_from_mileage_target_not_listed(self):
        Vehicle.objects.filter(pk=self.v.pk).update(next_service_km=50000)
        order(self.ws, self.c, self.v, status='delivered', odometer=42000)
        self.assertEqual(self.rows(), [])

    def test_send_marks_reminded_and_redirects_to_whatsapp(self):
        r = self.client.post(reverse('customers:reminder_send', args=[self.v.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith('https://wa.me/97455512345?text='))
        self.assertIn('4821', r['Location'])
        self.v.refresh_from_db()
        self.assertIsNotNone(self.v.reminded_at)

    def test_send_needs_post_and_own_workshop(self):
        self.assertEqual(self.client.get(reverse('customers:reminder_send', args=[self.v.pk])).status_code, 405)
        ws2, _, _, v2 = shop('B')
        self.assertEqual(self.client.post(reverse('customers:reminder_send', args=[v2.pk])).status_code, 404)

    def test_booking_confirmation_link_prefilled(self):
        BookingRequest.objects.create(workshop=self.ws, vehicle=self.v, preferred_date=self.today + timedelta(days=2))
        item = self.client.get(reverse('customers:bookings')).context['items'][0]
        self.assertTrue(item.wa.startswith('https://wa.me/97455512345?text='))


class DashboardKpiTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.client.login(username='o_A', password='pass123')

    def test_receivable_is_billed_minus_discount_minus_paid(self):
        o = order(self.ws, self.c, self.v, status='delivered')
        WorkOrderItem.objects.create(order=o, kind='labor', description='Work', quantity=2, unit_price=100)
        inv = Invoice.objects.create(workshop=self.ws, order=o, discount=30)
        Payment.objects.create(invoice=inv, amount=50)
        self.assertEqual(self.client.get('/').context['receivable'], Decimal('120'))

    def test_receivable_ignores_other_workshops(self):
        ws2, _, c2, v2 = shop('B')
        o = order(ws2, c2, v2)
        WorkOrderItem.objects.create(order=o, kind='labor', description='Work', quantity=1, unit_price=500)
        Invoice.objects.create(workshop=ws2, order=o)
        self.assertEqual(self.client.get('/').context['receivable'], 0)

    def test_late_jobs_counts_only_overruns(self):
        now = timezone.now()
        order(self.ws, self.c, self.v, status='in_progress', started_at=now - timedelta(minutes=90), estimated_minutes=60)
        order(self.ws, self.c, self.v, status='in_progress', started_at=now - timedelta(minutes=10), estimated_minutes=60)
        order(self.ws, self.c, self.v, status='in_progress')  # no estimate: never "late"
        self.assertEqual(self.client.get('/').context['late'], 1)

    def test_technician_does_not_see_money(self):
        User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='tech', password='pass123')
        r = self.client.get('/')
        self.assertIsNone(r.context['receivable'])
        self.assertIsNone(r.context['paid_today'])


class InvoicePrintTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A', tax_number='TX-77')
        o = order(self.ws, self.c, self.v, status='delivered')
        WorkOrderItem.objects.create(order=o, kind='labor', description='Brake service', quantity=1, unit_price=200)
        self.inv = Invoice.objects.create(workshop=self.ws, order=o, discount=10)
        self.client.login(username='o_A', password='pass123')
        self.url = reverse('invoices:print', args=[self.inv.pk])

    def test_english_copy_is_ltr_and_all_english(self):
        r = self.client.get(self.url, {'lang': 'en'})
        self.assertContains(r, 'dir="ltr"')
        self.assertContains(r, 'Subtotal')
        self.assertContains(r, 'Brake service')
        self.assertContains(r, 'TX-77')
        self.assertContains(r, '<svg')  # QR
        self.assertNotRegex(r.content.decode().split('<div class="sheet">')[1], r'[؀-ۿ]')

    def test_revised_copy_is_marked_in_the_sheet_language(self):
        from apps.billing.models import InvoiceRevision
        InvoiceRevision.objects.create(invoice=self.inv, reason='fix', total_before=1, total_after=1, changes=[])
        self.assertContains(self.client.get(self.url, {'lang': 'en'}), 'Revised copy')
        self.assertContains(self.client.get(self.url, {'lang': 'ar'}), 'نسخة معدّلة')

    def test_arabic_copy_is_rtl(self):
        r = self.client.get(self.url, {'lang': 'ar'})
        self.assertContains(r, 'dir="rtl"')
        self.assertContains(r, 'الإجمالي الفرعي')
        self.assertNotContains(r, 'Subtotal')

    def test_default_is_bilingual_and_bad_value_falls_back(self):
        for params in ({}, {'lang': 'xx'}):
            r = self.client.get(self.url, params)
            self.assertContains(r, 'الإجمالي الفرعي<i lang="en" dir="ltr">Subtotal</i>')

    def test_status_and_payments_shown_in_sheet_language(self):
        Payment.objects.create(invoice=self.inv, amount=50, method='card')
        r = self.client.get(self.url, {'lang': 'en'})
        self.assertContains(r, 'Partially paid')
        self.assertContains(r, 'Card')
        r = self.client.get(self.url, {'lang': 'ar'})
        self.assertContains(r, 'مدفوعة جزئياً')

    def test_amounts_match_invoice(self):
        r = self.client.get(self.url, {'lang': 'en'})
        self.assertContains(r, '190')  # 200 - 10 discount

    def test_other_workshop_cannot_print(self):
        ws2, _, _, _ = shop('B')
        User.objects.create_user('o2', password='pass123', workshop=ws2)
        self.client.login(username='o2', password='pass123')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_technician_blocked(self):
        User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.client.get(self.url).status_code, 403)


class EnglishUiTests(TestCase):
    """With the UI switched to English no page may show Arabic copy (data here is English, so any Arabic is untranslated UI)."""
    ALLOWED = ('قطر', 'قطـر')  # plate artwork; the language switcher (names the target language in its own script) is stripped below

    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A', tax_number='TX-1')
        self.part = Part.objects.create(workshop=self.ws, name='Filter', quantity=1, min_quantity=2)
        o = order(self.ws, self.c, self.v, status='delivered', odometer=1000)
        WorkOrderItem.objects.create(order=o, kind='part', description='Filter', quantity=1, unit_price=10, part=self.part)
        self.inv = Invoice.objects.create(workshop=self.ws, order=o)
        self.o = o
        BookingRequest.objects.create(workshop=self.ws, vehicle=self.v, preferred_date=timezone.localdate())
        Vehicle.objects.filter(pk=self.v.pk).update(next_service_date=timezone.localdate(), next_service_km=1200)
        self.client.login(username='o_A', password='pass123')
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})

    def test_main_pages_have_no_arabic(self):
        self.maxDiff = None
        urls = [reverse('dashboard'), reverse('orders:list'), reverse('orders:detail', args=[self.o.pk]),
                reverse('orders:bays'), reverse('customers:list'), reverse('customers:detail', args=[self.c.pk]),
                reverse('customers:vehicle_detail', args=[self.v.pk]), reverse('customers:reminders'),
                reverse('customers:bookings'), reverse('invoices:list'), reverse('invoices:detail', args=[self.inv.pk]),
                reverse('inventory:list'), reverse('inventory:history', args=[self.part.pk]),
                reverse('reports:overview'), reverse('workshop_settings'), reverse('payroll:technicians'),
                reverse('finance:home'), reverse('finance:entries'), reverse('finance:cashboxes'), reverse('expenses'),
                reverse('finance:customer', args=[self.c.pk]), reverse('finance:customer', args=[self.c.pk]) + f'?vehicle={self.v.pk}']
        Payment.objects.create(invoice=self.inv, amount=5, method='cash').delete()   # a reversal row must read in English too
        from apps.finance.models import Cashbox
        urls.append(reverse('finance:cashbox', args=[Cashbox.objects.get(workshop=self.ws, kind='cash').pk]))
        from apps.inventory.models import PurchaseLine, PurchaseOrder, StockCount, Supplier, move_stock, reverse_movement
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        bought = move_stock(self.part, 3, 'purchase', unit_cost=4, supplier=sup, note='bulk')
        reverse_movement(bought)    # a reversal and a reversed row must read in English too
        move_stock(self.part, -1, 'damage')
        move_stock(self.part, -1, 'count', count=StockCount.objects.create(workshop=self.ws))
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=sup, status='partial')
        PurchaseLine.objects.create(po=po, part=self.part, quantity=5, unit_cost=4, received=2)
        from apps.billing.models import InvoiceRevision
        InvoiceRevision.objects.create(invoice=self.inv, reason='fix', total_before=10, total_after=8, changes=[
            {'op': 'add', 'desc': 'Wash', 'new': '1'}, {'op': 'remove', 'desc': 'Old', 'old': '1'},
            {'op': 'qty', 'desc': 'Pads', 'old': '2', 'new': '1'}, {'op': 'price', 'desc': 'Pads', 'old': '5', 'new': '4'},
            {'op': 'discount', 'desc': '', 'old': '0', 'new': '2'}])
        from apps.finance.services import default_cashbox
        from apps.payroll import services as pay
        from apps.payroll.models import Employee
        emp = Employee.objects.create(workshop=self.ws, name='Sam', job_title='Mechanic', pay_type='daily', rate=50)
        day = timezone.localdate().replace(day=1)
        cb = default_cashbox(self.ws.pk, 'cash')
        adv = pay.create_advance(self.ws, self.owner, emp, 100, day, cb, 'rent')
        bon = pay.create_incentive(self.ws, self.owner, emp, 'bonus', 30, 'good', day)
        pay.create_incentive(self.ws, self.owner, emp, 'deduction', 10, 'late', day)
        paid = pay.create_payslip(self.ws, self.owner, emp, day, day, 500, cb, advance_ids=[adv.pk], incentive_ids=[bon.pk], units=10)
        pay.pay_payslip(paid)
        pay.cancel_payslip(paid)     # a reversed pair of entries must read in English as well
        from datetime import timedelta as _td
        prev = day - _td(days=1)
        older = prev.replace(day=1) - _td(days=1)
        draft = pay.create_payslip(self.ws, self.owner, emp, prev, prev, 400, cb)
        paid2 = pay.create_payslip(self.ws, self.owner, emp, older, older, 100, cb)
        pay.pay_payslip(paid2)
        urls += [reverse('payroll:home'), reverse('payroll:advances'), reverse('payroll:incentives'), reverse('payroll:payslips'),
                 reverse('payroll:payslip', args=[paid.pk]), reverse('payroll:payslip', args=[draft.pk]), reverse('payroll:payslip', args=[paid2.pk]),
                 reverse('payroll:payslip_new') + f'?employee={emp.pk}', reverse('payroll:report'), reverse('payroll:technicians'),
                 reverse('payroll:employee_new'), reverse('payroll:employee_edit', args=[emp.pk]), reverse('finance:employee', args=[emp.pk])]
        urls += [reverse('invoices:edit', args=[self.inv.pk]),
                 reverse('inventory:movements'), reverse('inventory:move'), reverse('inventory:count'), reverse('inventory:report'),
                 reverse('inventory:po_list'), reverse('inventory:po_detail', args=[po.pk]), reverse('inventory:suppliers'),
                 reverse('finance:supplier', args=[sup.pk]), reverse('finance:entries')]
        leaks = []
        for u in urls:
            r = self.client.get(u)
            self.assertEqual(r.status_code, 200, u)
            html = re.sub(r'<(script|style)\b.*?</\1>', '', r.content.decode(), flags=re.S)
            html = re.sub(r'<svg\b.*?</svg>', '', html, flags=re.S)
            html = re.sub(r'<form class="langsw".*?</form>', '', html, flags=re.S)
            for w in self.ALLOWED:
                html = html.replace(w, '')
            leaks += [(u, m) for m in re.findall(r'[^<>\n]{0,25}[؀-ۿ]+[^<>\n]{0,25}', html)]
        self.assertEqual(leaks, [])

    def test_whatsapp_texts_follow_language(self):
        self.v.customer.language = 'en'
        self.v.customer.save()
        r = self.client.post(reverse('customers:reminder_send', args=[self.v.pk]))
        self.assertIn('routine%20service', r['Location'])
        self.assertNotRegex(r['Location'], r'%D8|%D9')  # no UTF-8 Arabic bytes


class DueCountConsistencyTests(TestCase):
    def test_dashboard_count_matches_reminders_list(self):
        ws, owner, c, v = shop('A')
        Vehicle.objects.filter(pk=v.pk).update(next_service_km=1000)
        order(ws, c, v, status='delivered', odometer=900)  # due by mileage only
        self.client.login(username='o_A', password='pass123')
        self.assertEqual(self.client.get('/').context['due_service'], 1)
        self.assertEqual(len(self.client.get(reverse('customers:reminders')).context['rows']), 1)


class PaginationTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        for i in range(39):  # 40 orders in total with the one below
            order(self.ws, self.c, self.v, status='ready' if i % 2 else 'received')
        order(self.ws, self.c, self.v, status='delivered')
        self.client.login(username='o_A', password='pass123')

    def test_orders_list_is_15_per_page(self):
        r = self.client.get(reverse('orders:list'))
        self.assertEqual((len(r.context['orders']), r.context['pager']['total']), (15, 40))
        self.assertEqual(len(self.client.get(reverse('orders:list'), {'page': 3}).context['orders']), 10)

    def test_junk_or_out_of_range_page_falls_back(self):
        for page in ('abc', '99', '-4', '0'):
            r = self.client.get(reverse('orders:list'), {'page': page})
            self.assertEqual(r.status_code, 200, page)
            self.assertTrue(1 <= len(r.context['orders']) <= 15)

    def test_status_filter_survives_paging(self):
        r = self.client.get(reverse('orders:list'), {'status': 'ready'})
        self.assertEqual(r.context['pager']['total'], 19)
        self.assertEqual(r.context['pager']['query'], 'status=ready')
        self.assertContains(r, 'status=ready&amp;page=2')

    def test_single_page_has_no_pager(self):
        r = self.client.get(reverse('orders:list'), {'status': 'delivered'})
        self.assertNotContains(r, 'class="pager"')

    def test_other_workshop_orders_not_counted(self):
        ws2, _, c2, v2 = shop('B')
        order(ws2, c2, v2)
        self.assertEqual(self.client.get(reverse('orders:list')).context['pager']['total'], 40)

    def test_page_number_gaps(self):
        from apps.core.pagination import paginate
        from django.test import RequestFactory
        r = RequestFactory().get('/', {'page': 5})
        _, pager = paginate(r, list(range(15 * 10)))
        self.assertEqual(pager['numbers'], [1, None, 4, 5, 6, None, 10])


class DataTableMarkupTests(TestCase):
    """Every list table is a DataTable (desktop sorting + 15/page, cards on phones); the vendor files ship with the project."""
    LIST_PAGES = ['invoices:list', 'customers:list', 'customers:reminders', 'customers:bookings', 'inventory:list',
                  'reports:overview', 'payroll:home']
    # tables that are documents, not lists (invoice lines with totals, the public quote, the printed invoice)
    NOT_LISTS = {'billing/detail.html', 'billing/print.html', 'workorders/track.html', 'inventory/po_detail.html',
                 'console/_barchart.html', # the "show the numbers" table under each platform chart
                 'console/reports.html',   # the platform's monthly revenue table with a totals row, read as a whole
                 'payroll/report.html',    # month tables that are read as a whole, never re-sorted or paged
                 'billing/edit.html',      # the invoice editor: inputs per line, all of them must be submitted
                 'workorders/claim_print.html',   # an A4 document, not a list
                 'inventory/count.html',   # an entry form: DataTables would drop the typed rows that sit on other pages
                 # account statements (running balance: never re-sorted or paged), the finance summary, cash-box edit rows
                 'finance/statement.html', 'finance/home.html', 'finance/cashboxes.html'}

    def test_vendor_files_exist(self):
        from django.conf import settings
        for f in ('vendor/jquery.min.js', 'vendor/dataTables.min.js', 'js/tables.js'):
            self.assertTrue((settings.BASE_DIR / 'static' / f).exists(), f)

    def test_every_list_template_table_is_a_datatable(self):
        from django.conf import settings
        import re
        bad = []
        for path in (settings.BASE_DIR / 'templates').rglob('*.html'):
            rel = str(path.relative_to(settings.BASE_DIR / 'templates'))
            if rel in self.NOT_LISTS:
                continue
            for m in re.finditer(r'<table\b[^>]*>', path.read_text(encoding='utf8')):
                if 'class="dt"' not in m.group(0):
                    bad.append(rel)
        self.assertEqual(bad, [])

    def test_pages_load_datatables_and_have_thead(self):
        ws, owner, c, v = shop('A')
        order(ws, c, v, status='delivered', odometer=100)
        Part.objects.create(workshop=ws, name='P', quantity=1)
        BookingRequest.objects.create(workshop=ws, vehicle=v, preferred_date=timezone.localdate())
        Vehicle.objects.filter(pk=v.pk).update(next_service_date=timezone.localdate())
        self.client.login(username='o_A', password='pass123')
        for name in self.LIST_PAGES:
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('vendor/dataTables.min.js', html, name)
            self.assertIn('<table class="dt"', html, name)
            self.assertIn('<thead>', html, name)

    def test_cells_with_mixed_content_carry_sort_keys(self):
        """Sort keys must be plain numbers even in the Arabic UI (no decimal comma), or DataTables sorts them as text."""
        import re
        ws, owner, c, v = shop('A')
        o = order(ws, c, v, status='delivered')
        WorkOrderItem.objects.create(order=o, kind='labor', description='W', quantity=1, unit_price=100)
        Invoice.objects.create(workshop=ws, order=o)
        Part.objects.create(workshop=ws, name='P', quantity=Decimal('7.5'))
        self.client.login(username='o_A', password='pass123')
        for lang in ('ar', 'en'):
            self.client.post(reverse('set_language'), {'language': lang, 'next': '/'})
            inv = self.client.get(reverse('invoices:list')).content.decode()
            keys = re.findall(r'data-order="([^"]*)"', inv)
            self.assertTrue(any(float(k) == 100 for k in keys if re.fullmatch(r'[\d.]+', k)), (lang, keys))
            self.assertNotRegex(inv, r'data-order="\d+,\d+"')
            inv = self.client.get(reverse('inventory:list')).content.decode()
            self.assertIn('data-order="7.50"', inv)
