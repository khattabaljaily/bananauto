from decimal import Decimal

from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.billing.models import Invoice, InvoiceRevision, Payment
from apps.core.models import ActivityLog
from apps.core.test_ops import order, shop
from apps.finance.models import Entry
from apps.inventory.models import Part, StockMovement
from apps.workorders.models import WorkOrderItem

D = Decimal


def owed(c):
    return Entry.objects.filter(customer=c).aggregate(s=Sum('customer_amount'))['s'] or D('0')


class InvoiceCase(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.part = Part.objects.create(workshop=self.ws, name='Brake pads', quantity=10, cost=40, price=80, min_quantity=2)
        self.o = order(self.ws, self.c, self.v, status='in_progress')
        self.labor = WorkOrderItem.objects.create(order=self.o, kind='labor', description='Fitting', quantity=1, unit_price=100)
        self.pads = WorkOrderItem.objects.create(order=self.o, kind='part', description='Brake pads', quantity=2, unit_price=80,
                                                 unit_cost=40, part=self.part)
        self.inv = Invoice.objects.create(workshop=self.ws, order=self.o)   # 100 + 2*80 = 260
        self.client.login(username='o_A', password='pass123')
        self.url = reverse('invoices:edit', args=[self.inv.pk])

    def deliver(self):
        self.client.post(reverse('orders:set_status', args=[self.o.pk]), {'status': 'delivered'})
        self.part.refresh_from_db()

    def post(self, **kw):
        data = {f'q_{self.labor.pk}': '1', f'p_{self.labor.pk}': '100', f'q_{self.pads.pk}': '2', f'p_{self.pads.pk}': '80',
                'discount': '0', 'reason': 'customer request'}
        data.update(kw)
        return self.client.post(self.url, data)

    def total(self):
        return Invoice.objects.get(pk=self.inv.pk).total


class EditBasicsTests(InvoiceCase):
    def test_page_renders_with_every_line(self):
        r = self.client.get(self.url)
        self.assertContains(r, 'Fitting')
        self.assertContains(r, 'Brake pads')

    def test_changing_a_price_and_discount_updates_the_invoice(self):
        r = self.post(**{f'p_{self.labor.pk}': '120', 'discount': '10'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.total(), 270)   # 120 + 160 - 10
        rev = InvoiceRevision.objects.get()
        self.assertEqual((rev.reason, rev.total_before, rev.total_after, rev.user), ('customer request', 260, 270, self.owner))
        self.assertEqual({c['op'] for c in rev.changes}, {'price', 'discount'})
        self.assertTrue(ActivityLog.objects.filter(action='invoice_edit').exists())

    def test_nothing_changed_saves_nothing(self):
        self.post()
        self.assertEqual(InvoiceRevision.objects.count(), 0)

    def test_reason_is_required_and_bad_numbers_are_refused(self):
        self.post(reason='')
        self.post(**{f'q_{self.pads.pk}': '0'})
        self.post(**{f'p_{self.labor.pk}': 'abc'})
        self.post(discount='999')
        self.assertEqual((InvoiceRevision.objects.count(), self.total()), (0, 260))

    def test_at_least_one_line_must_stay(self):
        self.post(**{f'rm_{self.labor.pk}': 'on', f'rm_{self.pads.pk}': 'on'})
        self.assertEqual(self.o.items.count(), 2)

    def test_total_cannot_drop_below_what_was_paid(self):
        Payment.objects.create(invoice=self.inv, amount=200, method='cash')
        self.post(**{f'rm_{self.pads.pk}': 'on'})   # would be 100 < 200 paid
        self.assertEqual((self.o.items.count(), self.total()), (2, 260))
        self.post(discount='50')   # 210 >= 200 is fine
        self.assertEqual(self.total(), 210)

    def test_cancelled_orders_cannot_be_edited_and_other_workshops_get_404(self):
        ws2, _o, _c, _v = shop('B')
        o2 = order(ws2, _c, _v, status='in_progress')
        WorkOrderItem.objects.create(order=o2, kind='labor', description='x', quantity=1, unit_price=5)
        inv2 = Invoice.objects.create(workshop=ws2, order=o2)
        self.assertEqual(self.client.get(reverse('invoices:edit', args=[inv2.pk])).status_code, 404)
        self.o.status = 'cancelled'
        self.o.save()
        self.assertEqual(self.post(discount='5').status_code, 302)
        self.assertEqual(self.total(), 260)   # unchanged by the refused edit
        self.assertEqual(InvoiceRevision.objects.count(), 0)

    def test_revision_history_and_revised_mark_show(self):
        self.post(discount='10')
        self.assertContains(self.client.get(reverse('invoices:detail', args=[self.inv.pk])), 'customer request')
        self.assertContains(self.client.get(reverse('invoices:print', args=[self.inv.pk])), 'pill partial')


class EditAndStockTests(InvoiceCase):
    def setUp(self):
        super().setUp()
        self.deliver()   # 2 pads leave the shelf: 10 -> 8
        self.assertEqual(self.part.quantity, 8)

    def test_lowering_a_stock_part_quantity_is_a_customer_return(self):
        self.post(**{f'q_{self.pads.pk}': '1'})
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 9)
        m = StockMovement.objects.filter(order=self.o).order_by('id').last()
        self.assertEqual((m.reason, m.delta), ('return_in', 1))
        self.assertIn(f'#{self.inv.number}', m.note)
        self.assertEqual(self.total(), 180)

    def test_raising_the_quantity_takes_more_from_stock(self):
        self.post(**{f'q_{self.pads.pk}': '5'})
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 5)
        self.assertEqual(StockMovement.objects.filter(order=self.o, reason='order').count(), 2)

    def test_removing_the_part_line_returns_everything(self):
        self.post(**{f'rm_{self.pads.pk}': 'on'})
        self.part.refresh_from_db()
        self.assertEqual((self.part.quantity, self.total()), (10, 100))

    def test_price_only_change_does_not_touch_stock(self):
        self.post(**{f'p_{self.pads.pk}': '90'})
        self.assertEqual(StockMovement.objects.filter(order=self.o).count(), 1)   # only the delivery itself

    def test_adding_a_stock_part_by_name_links_and_deducts_it(self):
        other = Part.objects.create(workshop=self.ws, name='Oil', quantity=5, cost=10, price=30)
        self.post(**{'new-description': 'oil', 'new-quantity': '2', 'new-unit_price': '30', 'new-kind': 'labor'})   # name only
        other.refresh_from_db()
        item = self.o.items.get(description='oil')
        self.assertEqual((item.part_id, item.kind, other.quantity, item.unit_cost), (other.pk, 'part', 3, 10))
        self.assertEqual(self.total(), 320)

    def test_adding_a_free_item_leaves_stock_alone(self):
        self.post(**{'new-description': 'Wash', 'new-quantity': '1', 'new-unit_price': '25', 'new-kind': 'labor'})
        item = self.o.items.get(description='Wash')
        self.assertEqual((item.part_id, item.kind), (None, 'labor'))
        self.assertEqual(StockMovement.objects.filter(order=self.o).count(), 1)
        self.assertEqual(self.total(), 285)

    def test_an_undelivered_order_only_changes_the_reservation(self):
        o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=o, kind='part', description='Brake pads', quantity=3, unit_price=80, part=self.part)
        inv = Invoice.objects.create(workshop=self.ws, order=o)
        item = o.items.get()
        before = StockMovement.objects.count()
        self.client.post(reverse('invoices:edit', args=[inv.pk]), {f'q_{item.pk}': '1', f'p_{item.pk}': '80', 'discount': '0', 'reason': 'fewer'})
        self.part.refresh_from_db()
        self.assertEqual((StockMovement.objects.count(), self.part.quantity), (before, 8))
        from apps.inventory.models import reserved_map
        self.assertEqual(reserved_map(self.ws)[self.part.pk], 1)

    def test_an_edit_that_needs_more_than_the_shelf_is_refused_whole(self):
        before = Part.objects.get(pk=self.part.pk).quantity if hasattr(self, 'part') else None
        total = Invoice.objects.get().total
        r = self.client.post(self.url, {f'q_{self.labor.pk}': '1', f'p_{self.labor.pk}': '100', f'q_{self.pads.pk}': '20',
                                        f'p_{self.pads.pk}': '80', 'discount': '0', 'reason': 'more'}, follow=True)
        self.assertContains(r, 'المخزون لا يكفي')
        self.assertEqual(Invoice.objects.get().total, total)
        self.pads.refresh_from_db()
        self.assertNotEqual(self.pads.quantity, 20)

class EditAndLedgerTests(InvoiceCase):
    def test_one_edit_leaves_one_reversal_and_one_corrected_entry(self):
        Payment.objects.create(invoice=self.inv, amount=100, method='cash')
        self.post(**{f'p_{self.labor.pk}': '150', f'q_{self.pads.pk}': '3', 'discount': '20'})   # several lines at once
        rows = list(Entry.objects.filter(kind='invoice').order_by('id'))
        self.assertEqual([(e.customer_amount, e.reverses_id is not None) for e in rows],
                         [(D('260'), False), (D('-260'), True), (D('370'), False)])   # 150 + 240 - 20
        self.assertEqual(owed(self.c), 270)   # 370 billed - 100 paid

    def test_edit_after_payment_keeps_the_payment_untouched(self):
        Payment.objects.create(invoice=self.inv, amount=260, method='card')
        self.post(discount='60')   # now overpaid by 60 is refused: total 200 < 260
        self.assertEqual(self.total(), 260)
        self.post(**{f'p_{self.labor.pk}': '150'})   # raising is fine; 310 total, 50 left
        self.assertEqual(owed(self.c), 50)
        self.assertEqual(Payment.objects.count(), 1)


class UnifiedItemFieldTests(InvoiceCase):
    def test_a_typed_stock_name_links_the_part_even_without_javascript(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:item_add', args=[o.pk]), {'kind': 'labor', 'description': 'BRAKE PADS', 'quantity': '1', 'unit_price': '80'})
        item = o.items.get()
        self.assertEqual((item.part_id, item.kind, item.unit_cost), (self.part.pk, 'part', 40))

    def test_unknown_text_stays_a_free_line_of_the_chosen_kind(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:item_add', args=[o.pk]), {'kind': 'labor', 'description': 'Diagnosis', 'quantity': '1', 'unit_price': '50'})
        item = o.items.get()
        self.assertEqual((item.part_id, item.kind), (None, 'labor'))

    def test_picking_the_part_id_still_works_and_fills_the_price(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:item_add', args=[o.pk]), {'kind': 'part', 'part': self.part.pk, 'quantity': '1'})
        item = o.items.get()
        self.assertEqual((item.description, item.unit_price, item.part_id), ('Brake pads', 80, self.part.pk))

    def test_order_page_has_one_description_box_with_the_stock_list(self):
        o = order(self.ws, self.c, self.v)
        html = self.client.get(reverse('orders:detail', args=[o.pk])).content.decode()
        self.assertIn('data-if="desc"', html)
        self.assertIn('<datalist id="parts-add">', html)
        self.assertIn('data-pk="%d"' % self.part.pk, html)
        self.assertNotIn('من المخزن (اختياري)', html)
