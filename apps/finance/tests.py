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
        self.post(kind='transfer', amount='60', to_cashbox=self.bank().pk)
        self.assertEqual((self.cash().balance, self.bank().balance), (-60, 60))

    def test_transfer_to_same_box_is_refused(self):
        self.post(kind='transfer', to_cashbox=self.cash().pk)
        self.assertFalse(Voucher.objects.exists())

    def test_supplier_payment_reduces_what_we_owe(self):
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        self.post(kind='supplier_payment', supplier=sup.pk, amount='40')
        self.assertEqual(bal(self.entries(supplier=sup), 'supplier_amount'), -40)
        self.assertEqual(self.cash().balance, -40)

    def test_cancelled_voucher_is_reversed(self):
        self.post(kind='owner_out', amount='70')
        v = Voucher.objects.get()
        self.client.post(reverse('finance:voucher_cancel', args=[v.pk]))
        self.assertEqual(self.entries(voucher=v).count(), 2)
        self.assertEqual(self.cash().balance, 0)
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
        self.client.post(reverse('invoices:pay', args=[self.inv.pk]), {'amount': '100', 'method': 'cash', 'cashbox': bank.pk})
        self.assertEqual(bank.balance, 100)
        e = self.entries(kind='payment').get()
        self.assertEqual(e.created_by.username, 'adv')
