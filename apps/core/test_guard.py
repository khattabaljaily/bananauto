"""Data integrity under repeated and simultaneous requests, and the no-negative-balance rules."""
import threading
from decimal import Decimal

from django.db import connection
from django.db.models import Sum
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.billing.models import Invoice
from apps.finance.models import Entry
from apps.finance.services import default_cashbox
from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, StockMovement, Supplier
from apps.workorders.models import WorkOrder, WorkOrderItem
from apps.workorders.tests import make_shop


def invoice_of(ws, c, v, price=1000):
    o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x', status='approved')
    WorkOrderItem.objects.create(order=o, kind='labor', description='Job', quantity=1, unit_price=price)
    return Invoice.objects.create(workshop=ws, order=o)


class OnceTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')

    def test_the_same_form_sent_twice_is_carried_out_once(self):
        inv = invoice_of(self.ws, self.c, self.v)
        url, data = reverse('invoices:pay', args=[inv.pk]), {'amount': '100', 'method': 'cash', '_once': 'abc'}
        self.client.post(url, data)
        self.client.post(url, data)
        self.assertEqual(inv.payments.count(), 1)
        self.client.post(url, dict(data, amount='50'))      # same page, a different payment typed
        self.assertEqual(inv.payments.count(), 2)

    def test_a_refused_form_may_be_sent_again(self):
        box = default_cashbox(self.ws.pk, 'cash')
        data = {'category': 'rent', 'amount': '10', 'date': str(timezone.localdate()), 'cashbox': box.pk, '_once': 'k1'}
        self.client.post(reverse('expenses'), data)                 # the box is empty: refused
        self.assertEqual(Entry.objects.filter(kind='expense').count(), 0)
        box.opening_balance = 100
        box.save()
        self.client.post(reverse('expenses'), data)
        self.assertEqual(Entry.objects.filter(kind='expense').count(), 1)


class SimultaneousTests(TransactionTestCase):
    """Real threads on the real database engine: the cases that corrupted money and stock."""
    serialized_rollback = True

    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')

    def together(self, n, url, data):
        clients = []
        for _ in range(n):
            c = Client()
            c.force_login(self.owner)
            clients.append(c)
        gate, codes = threading.Barrier(n), []

        def run(c):
            try:
                gate.wait()
                codes.append(c.post(url, data).status_code)
            finally:
                connection.close()
        threads = [threading.Thread(target=run, args=(c,)) for c in clients]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual([x for x in codes if x >= 500], [])
        self.assertEqual(len(codes), n)

    def test_payments_never_exceed_the_invoice(self):
        inv = invoice_of(self.ws, self.c, self.v)
        self.together(6, reverse('invoices:pay', args=[inv.pk]), {'amount': '400', 'method': 'cash'})
        self.assertEqual(inv.payments.aggregate(s=Sum('amount'))['s'], Decimal('800'))

    def test_purchases_all_reach_the_shelf(self):
        part = Part.objects.create(workshop=self.ws, name='P')
        sup = Supplier.objects.create(workshop=self.ws, name='S')
        self.together(8, reverse('inventory:move'), {'kind': 'purchase', 'part': part.pk, 'quantity': '1', 'unit_cost': '10', 'supplier': sup.pk})
        part.refresh_from_db()
        self.assertEqual(part.quantity, 8)
        self.assertEqual(part.movements.aggregate(s=Sum('delta'))['s'], 8)

    def test_a_purchase_order_is_received_once(self):
        part = Part.objects.create(workshop=self.ws, name='P')
        sup = Supplier.objects.create(workshop=self.ws, name='S')
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=sup, status='sent')
        line = PurchaseLine.objects.create(po=po, part=part, quantity=4, unit_cost=30)
        self.together(6, reverse('inventory:po_update', args=[po.pk]), {'action': 'receive'})
        part.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual((part.quantity, line.received), (4, 4))
        self.assertEqual(Entry.objects.filter(supplier=sup).aggregate(s=Sum('supplier_amount'))['s'], 120)

    def test_delivery_takes_the_parts_once_and_numbers_never_clash(self):
        part = Part.objects.create(workshop=self.ws, name='P', quantity=10)
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x', status='ready')
        WorkOrderItem.objects.create(order=o, kind='part', part=part, description='P', quantity=2, unit_price=5)
        self.together(6, reverse('orders:set_status', args=[o.pk]), {'status': 'delivered'})
        part.refresh_from_db()
        self.assertEqual(part.quantity, 8)
        self.assertEqual(StockMovement.objects.filter(part=part).count(), 1)
        self.together(8, reverse('orders:create'), {'vehicle': self.v.pk, 'complaint': 'n'})
        self.assertEqual(WorkOrder.objects.filter(complaint='n').count(), 8)


class StockLineTests(TestCase):
    def test_two_lines_of_one_part_both_leave_the_shelf(self):
        ws, owner, c, v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        part = Part.objects.create(workshop=ws, name='P', quantity=10)
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x', status='ready')
        for q in (2, 3):
            WorkOrderItem.objects.create(order=o, kind='part', part=part, description='P', quantity=q, unit_price=1)
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'delivered'})
        part.refresh_from_db()
        self.assertEqual(part.quantity, 5)
