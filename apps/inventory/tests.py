from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.core.test_ops import order, shop
from apps.finance.models import Entry
from apps.finance.services import default_cashbox
from apps.workorders.models import WorkOrderItem

from .models import (Part, PurchaseLine, PurchaseOrder, StockCount, StockMovement, Supplier, move_stock, reserved_map,
                     reverse_movement)

D = Decimal


def owed(supplier):
    return Entry.objects.filter(supplier=supplier).aggregate(s=Sum('supplier_amount'))['s'] or D('0')


def cash(ws, kind='cash'):
    return default_cashbox(ws.pk, kind)


class StockCase(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        self.part = Part.objects.create(workshop=self.ws, name='Pads', quantity=10, cost=10, price=30, min_quantity=2)
        self.client.login(username='o_A', password='pass123')

    def move(self, **kw):
        data = {'kind': 'purchase', 'part': self.part.pk, 'quantity': '10', 'unit_cost': '20', 'supplier': self.sup.pk}
        data.update(kw)
        return self.client.post(reverse('inventory:move'), data)


class AverageCostTests(StockCase):
    def test_purchase_reaverages_the_cost(self):
        self.move()   # 10 on hand @10 + 10 bought @20
        self.part.refresh_from_db()
        self.assertEqual((self.part.quantity, self.part.cost), (20, D('15.00')))

    def test_first_stock_after_empty_replaces_the_cost(self):
        Part.objects.filter(pk=self.part.pk).update(quantity=0)
        self.move(quantity='4', unit_cost='7')
        self.part.refresh_from_db()
        self.assertEqual(self.part.cost, D('7.00'))

    def test_consumption_is_valued_at_the_average_and_leaves_it_unchanged(self):
        self.move()
        o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=o, kind='part', description='Pads', quantity=2, unit_price=30, part=self.part)
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'delivered'})
        m = StockMovement.objects.get(reason='order')
        self.part.refresh_from_db()
        self.assertEqual((m.unit_cost, self.part.cost, self.part.quantity), (D('15.00'), D('15.00'), 18))

    def test_zero_priced_receipt_does_not_drag_the_average_down(self):
        move_stock(self.part, 5, 'receive', unit_cost=0)
        self.part.refresh_from_db()
        self.assertEqual(self.part.cost, D('10.00'))


class DirectPurchaseTests(StockCase):
    def test_on_account_is_owed_to_the_supplier(self):
        self.move()
        self.assertEqual(owed(self.sup), 200)
        e = Entry.objects.get(supplier=self.sup)
        self.assertEqual((e.kind, e.cash, e.ref), ('purchase', 0, 'Pads'))

    def test_paid_from_a_box_leaves_the_box_and_nets_the_supplier_to_zero(self):
        box = cash(self.ws)
        box.opening_balance = 1000
        box.save()
        self.move(cashbox=cash(self.ws).pk)
        self.assertEqual(cash(self.ws).balance, 800)
        self.assertEqual(owed(self.sup), 0)
        self.assertEqual(Entry.objects.filter(supplier=self.sup).count(), 2)   # the purchase and its payment both show

    def test_cash_purchase_without_supplier(self):
        box = cash(self.ws)
        box.opening_balance = 1000
        box.save()
        self.move(supplier='', cashbox=cash(self.ws).pk)
        self.assertEqual(cash(self.ws).balance, 800)

    def test_needs_a_supplier_or_a_box(self):
        self.move(supplier='')
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_supplier_return_credits_him_or_refunds_cash(self):
        self.move(kind='return_out', quantity='3', unit_cost='10')
        self.assertEqual((owed(self.sup), Part.objects.get(pk=self.part.pk).quantity), (-30, 7))
        self.move(kind='return_out', quantity='2', unit_cost='10', cashbox=cash(self.ws).pk)
        self.assertEqual(cash(self.ws).balance, 20)
        self.assertEqual(owed(self.sup), -30)   # refunded in cash: no extra credit left

    def test_cannot_return_or_scrap_more_than_is_in_stock(self):
        self.move(kind='damage', quantity='11')
        self.move(kind='return_out', quantity='11', unit_cost='10')
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_damage_touches_stock_only_and_customer_returns_are_not_a_manual_kind(self):
        self.move(kind='return_in', quantity='2')   # a part sold on an invoice comes back through that invoice instead
        self.move(kind='damage', quantity='1')
        self.part.refresh_from_db()
        self.assertEqual((self.part.quantity, StockMovement.objects.count()), (9, 1))
        self.assertFalse(Entry.objects.exists())

    def test_other_workshops_part_is_refused(self):
        ws2, _o, _c, _v = shop('B')
        other = Part.objects.create(workshop=ws2, name='Secret', quantity=5)
        self.move(part=other.pk, kind='damage', quantity='1')
        other.refresh_from_db()
        self.assertEqual((other.quantity, StockMovement.objects.count()), (5, 0))


class ReversalTests(StockCase):
    def test_reversing_a_purchase_restores_stock_and_cancels_the_ledger(self):
        self.move()
        m = StockMovement.objects.get()
        r = self.client.post(reverse('inventory:movement_reverse', args=[m.pk]))
        self.assertEqual(r.status_code, 302)
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 10)
        rev = StockMovement.objects.get(reverses=m)
        self.assertEqual((rev.delta, rev.reason), (-10, 'purchase'))
        self.assertEqual(owed(self.sup), 0)
        self.assertEqual(Entry.objects.filter(supplier=self.sup).count(), 2)   # original + reversal stay on the statement
        self.assertTrue(Entry.objects.filter(reverses__isnull=False, supplier=self.sup).exists())

    def test_a_movement_is_reversed_once_and_a_reversal_cannot_be_reversed(self):
        self.move(kind='damage', quantity='2')
        m = StockMovement.objects.get()
        for _ in range(2):
            self.client.post(reverse('inventory:movement_reverse', args=[m.pk]))
        rev = StockMovement.objects.get(reverses=m)
        self.client.post(reverse('inventory:movement_reverse', args=[rev.pk]))
        self.assertEqual(StockMovement.objects.count(), 2)
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 10)

    def test_receipts_and_order_consumption_are_not_reversible_by_hand(self):
        sup_part = Part.objects.create(workshop=self.ws, name='Oil', quantity=0)
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=self.sup)
        PurchaseLine.objects.create(po=po, part=sup_part, quantity=5, unit_cost=4)
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'receive'})
        receipt = StockMovement.objects.get(reason='receive')
        self.client.post(reverse('inventory:movement_reverse', args=[receipt.pk]))
        self.assertEqual(StockMovement.objects.filter(reverses__isnull=False).count(), 0)

    def test_only_the_owner_can_reverse(self):
        self.move(kind='damage', quantity='1')
        m = StockMovement.objects.get()
        User.objects.create_user('adv', password='pass123', workshop=self.ws, role='advisor')
        self.client.login(username='adv', password='pass123')
        self.assertEqual(self.client.post(reverse('inventory:movement_reverse', args=[m.pk])).status_code, 403)

    def test_reverse_helper_keeps_the_original_price_party_and_box(self):
        box = cash(self.ws)
        box.opening_balance = 1000
        box.save()
        self.move(cashbox=cash(self.ws).pk)
        m = StockMovement.objects.get()
        r = reverse_movement(m)
        self.assertEqual((r.unit_cost, r.supplier_id, r.cashbox_id, r.reverses_id), (m.unit_cost, self.sup.pk, m.cashbox_id, m.pk))
        self.assertEqual(cash(self.ws).balance, 1000)


class StockCountTests(StockCase):
    def setUp(self):
        super().setUp()
        self.other = Part.objects.create(workshop=self.ws, name='Oil', quantity=4, cost=5)

    def test_only_typed_rows_are_counted_and_only_differences_become_movements(self):
        r = self.client.post(reverse('inventory:count'), {f'c_{self.part.pk}': '8', f'c_{self.other.pk}': '4', 'note': 'shelf A'})
        sc = StockCount.objects.get()
        self.assertEqual(r.status_code, 302)
        self.assertIn(f'count={sc.pk}', r['Location'])
        m = StockMovement.objects.get()
        self.assertEqual((m.part, m.reason, m.delta, m.balance_after, m.count), (self.part, 'count', -2, 8, sc))
        self.other.refresh_from_db()
        self.assertEqual(self.other.quantity, 4)

    def test_untouched_rows_stay_untouched_and_no_differences_creates_no_count(self):
        self.client.post(reverse('inventory:count'), {f'c_{self.part.pk}': '10'})
        self.assertEqual((StockCount.objects.count(), StockMovement.objects.count()), (0, 0))

    def test_empty_or_invalid_submissions_change_nothing(self):
        self.client.post(reverse('inventory:count'), {})
        self.client.post(reverse('inventory:count'), {f'c_{self.part.pk}': '-1'})
        self.client.post(reverse('inventory:count'), {f'c_{self.part.pk}': 'x'})
        self.part.refresh_from_db()
        self.assertEqual((self.part.quantity, StockMovement.objects.count()), (10, 0))

    def test_count_numbers_run_per_workshop_and_movements_page_filters_by_count(self):
        self.client.post(reverse('inventory:count'), {f'c_{self.part.pk}': '9'})
        self.client.post(reverse('inventory:count'), {f'c_{self.part.pk}': '7'})
        self.assertEqual(list(StockCount.objects.order_by('number').values_list('number', flat=True)), [1, 2])
        r = self.client.get(reverse('inventory:movements'), {'count': StockCount.objects.get(number=2).pk})
        self.assertEqual([m.delta for m in r.context['items']], [-2])


class PartialReceiptTests(StockCase):
    def setUp(self):
        super().setUp()
        self.po = PurchaseOrder.objects.create(workshop=self.ws, supplier=self.sup, status='sent')
        self.line = PurchaseLine.objects.create(po=self.po, part=self.part, quantity=10, unit_cost=20)

    def receive(self, qty=None):
        data = {'action': 'receive'}
        if qty is not None:
            data[f'recv_{self.line.pk}'] = qty
        return self.client.post(reverse('inventory:po_update', args=[self.po.pk]), data)

    def test_partial_then_rest(self):
        self.receive('4')
        self.po.refresh_from_db()
        self.line.refresh_from_db()
        self.assertEqual((self.po.status, self.line.received, self.line.remaining), ('partial', 4, 6))
        self.assertEqual(owed(self.sup), 80)   # only what arrived is owed
        self.receive('6')
        self.po.refresh_from_db()
        self.assertEqual((self.po.status, owed(self.sup)), ('received', 200))
        self.part.refresh_from_db()
        self.assertEqual((self.part.quantity, self.part.cost), (20, D('15.00')))

    def test_no_figure_means_the_rest_arrived_and_extra_is_capped(self):
        self.receive()
        self.line.refresh_from_db()
        self.assertEqual(self.line.received, 10)
        self.receive('5')   # already complete: nothing more to receive
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 20)

    def test_cannot_receive_more_than_ordered(self):
        self.receive('99')
        self.line.refresh_from_db()
        self.assertEqual(self.line.received, 10)

    def test_cancelling_a_partial_order_keeps_what_arrived(self):
        self.receive('3')
        self.client.post(reverse('inventory:po_update', args=[self.po.pk]), {'action': 'cancel'})
        self.po.refresh_from_db()
        self.part.refresh_from_db()
        self.assertEqual((self.po.status, self.part.quantity, owed(self.sup)), ('cancelled', 13, 60))

    def test_receipt_entries_link_the_order_and_the_part(self):
        self.receive('4')
        e = Entry.objects.get(supplier=self.sup)
        self.assertEqual((e.po_id, e.ref, e.note), (self.po.pk, str(self.po.number), 'Pads'))

    def test_order_from_low_stock_ignores_fully_received_lines(self):
        Part.objects.filter(pk=self.part.pk).update(quantity=1, min_quantity=20)
        self.receive('4')   # still 6 outstanding → counts as on order
        self.client.post(reverse('inventory:po_from_low'))
        self.assertEqual(PurchaseOrder.objects.count(), 1)


class ReservedTests(StockCase):
    def approved_order(self, qty=3, status='approved'):
        o = order(self.ws, self.c, self.v, status=status)
        WorkOrderItem.objects.create(order=o, kind='part', description='Pads', quantity=qty, unit_price=30, part=self.part)
        return o

    def test_only_approved_undelivered_orders_reserve_stock(self):
        self.approved_order(3, 'approved')
        self.approved_order(2, 'ready')
        self.approved_order(5, 'received')    # still a quote: not promised yet
        self.approved_order(7, 'delivered')   # already left the shelf (or will have)
        self.assertEqual(reserved_map(self.ws)[self.part.pk], 5)

    def test_list_shows_reserved_and_available(self):
        self.approved_order(4)
        r = self.client.get(reverse('inventory:list'))
        (p, reserved, avail), = [row for row in r.context['rows'] if row[0].pk == self.part.pk]
        self.assertEqual((reserved, avail), (4, 6))

    def test_quote_warning_counts_what_other_orders_hold(self):
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        self.approved_order(8)
        o = order(self.ws, self.c, self.v)
        r = self.client.post(reverse('orders:item_add', args=[o.pk]),
                             {'kind': 'part', 'part': self.part.pk, 'quantity': '5', 'unit_price': '30'}, follow=True)
        self.assertContains(r, 'only 2')

    def test_excluding_an_order_removes_its_own_hold(self):
        o = self.approved_order(4)
        self.assertEqual(reserved_map(self.ws, exclude_order=o), {})


class ReportAndCardTests(StockCase):
    def test_report_totals_value_at_average_cost_and_flags_idle_stock(self):
        idle = Part.objects.create(workshop=self.ws, name='Dusty', quantity=3, cost=100)
        old = timezone.now() - timedelta(days=200)
        mv = move_stock(idle, 0, 'opening')
        StockMovement.objects.filter(pk=mv.pk).update(created_at=old)
        move_stock(self.part, 1, 'return_in')
        r = self.client.get(reverse('inventory:report'))
        self.assertEqual(r.context['total'], 10 * 11 + 300)   # (10 + 1 returned) @ 10, plus 3 @ 100
        flags = {row['p'].name: row['idle'] for row in r.context['rows']}
        self.assertEqual(flags, {'Pads': False, 'Dusty': True})
        self.assertEqual(r.context['idle_value'], 300)

    def test_item_card_opening_closing_add_up(self):
        old = timezone.now() - timedelta(days=200)
        earlier = move_stock(self.part, 5, 'return_in')
        StockMovement.objects.filter(pk=earlier.pk).update(created_at=old)
        self.client.post(reverse('inventory:move'), {'kind': 'damage', 'part': self.part.pk, 'quantity': '2'})
        r = self.client.get(reverse('inventory:history', args=[self.part.pk]))
        self.assertEqual((r.context['opening'], r.context['inflow'], r.context['outflow'], r.context['closing']), (5, 0, 2, 3))

    def test_movements_page_filters_and_shows_value(self):
        self.move(quantity='2', unit_cost='5')
        self.move(kind='damage', quantity='1')
        r = self.client.get(reverse('inventory:movements'), {'reason': 'purchase'})
        self.assertEqual([m.reason for m in r.context['items']], ['purchase'])
        self.assertEqual(r.context['value_in'], 10)
        other = self.client.get(reverse('inventory:movements'), {'part': Part.objects.create(workshop=self.ws, name='X').pk})
        self.assertEqual(other.context['items'], [])


class PartFormTests(StockCase):
    def test_unit_is_saved_and_shown(self):
        self.client.post(reverse('inventory:create'), {'name': 'Coolant', 'sku': '', 'unit': 'l', 'quantity': '0', 'min_quantity': '2', 'cost': '3', 'price': '6'})
        p = Part.objects.get(name='Coolant')
        self.assertEqual(p.unit, 'l')
        self.assertEqual(p.movements.count(), 0)   # nothing to open with

    def test_new_workshop_data_isolation_on_new_pages(self):
        ws2, _o, _c, _v = shop('B')
        Part.objects.create(workshop=ws2, name='Secret', quantity=1)
        for name in ('inventory:movements', 'inventory:count', 'inventory:report', 'inventory:list'):
            self.assertNotContains(self.client.get(reverse(name)), 'Secret')
