"""One workshop, one busy day, driven through the screens a person would use: opening balances, stock, purchases, sales,
payments, edits, cancellations, reversals, vouchers, stock counts, staff pay. After every phase the books are audited and
the numbers are compared with figures worked out by hand (the comments show the arithmetic), so a cancellation or an edit
that did not reach a report, a statement, a movement or a balance fails here.

Cash box "cash" (CB) and "bank" (BK) running totals, by phase:
  0 opening                        CB 1000  BK 5000
  2 supplier paid 300              CB 700
  3 rent 200, tools 50 then undone CB 500
  4 sale 1 paid 100 cash, 160 card CB 600   BK 5160
  5 card payment cancelled, edit, 90 card        BK 5000 -> 5090
  7 cancelled job: 50 in, refunded CB 600
  8 package 300 sold and undone    CB 600
  9 transfer 200, owner out 100 (undone), owner in 50, scrap 80, transfer 30 (undone)
                                   CB 530   BK 5290
 10 refund from supplier 12        CB 542
 11 advance 500; pay slips from the bank   CB 42   BK 2640
"""
from decimal import Decimal

from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.workorders.models import WorkOrder
from apps.accounts.models import User
from apps.billing.models import Invoice, InvoiceRevision, Payment
from apps.core.models import Expense
from apps.core.test_ops import order, shop
from apps.customers.models import Customer, PackagePurchase, ServicePackage, Vehicle
from apps.finance.management.commands.audit_books import audit
from apps.finance.models import Cashbox, Entry, Voucher
from apps.finance.services import default_cashbox
from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, StockMovement, Supplier
from apps.payroll.models import Advance, Employee, Incentive, Payslip

D = Decimal
TODAY = timezone.localdate().isoformat()
LONG_AGO = '2000-01-01'


class Base(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c1, self.v1 = shop('A')
        self.c2 = Customer.objects.create(workshop=self.ws, name='Second Customer', phone='55500002')
        self.v2 = Vehicle.objects.create(workshop=self.ws, customer=self.c2, plate='9999', make='Honda', model='Civic', year=2019)
        self.client.login(username='o_A', password='pass123')
        self.client.get(reverse('finance:cashboxes'))   # creates the default boxes
        self.cash = default_cashbox(self.ws.pk, 'cash')
        self.bank = default_cashbox(self.ws.pk, 'bank')
        self.entry_count = 0

    # ── helpers ──────────────────────────────────────────────────────────────
    def post(self, url_name, args=(), /, **data):
        r = self.client.post(reverse(url_name, args=list(args)), data)
        self.assertIn(r.status_code, (200, 302), f'{url_name} -> {r.status_code}')
        return r

    def get(self, url_name, args=(), /, **params):
        r = self.client.get(reverse(url_name, args=list(args)), params)
        self.assertEqual(r.status_code, 200, url_name)
        return r

    def bal(self, box):
        return Cashbox.objects.get(pk=box.pk).balance

    def owed(self, customer):
        return Entry.objects.filter(customer=customer).aggregate(s=Sum('customer_amount'))['s'] or D('0')

    def sup_owed(self, sup):
        return Entry.objects.filter(supplier=sup).aggregate(s=Sum('supplier_amount'))['s'] or D('0')

    def emp_bal(self, emp):
        return Entry.objects.filter(employee=emp).aggregate(s=Sum('employee_amount'))['s'] or D('0')

    def part(self, name):
        return Part.objects.get(workshop=self.ws, name=name)

    def report(self):
        return self.get('reports:overview').context

    def books(self, phase):
        """Everything must still add up, and the append-only ledger must only ever grow."""
        problems, warnings = audit(self.ws)
        self.assertEqual((problems, warnings), ([], []), f'phase {phase}')
        n = Entry.objects.count()
        self.assertGreaterEqual(n, self.entry_count, f'phase {phase}: ledger entries disappeared')
        self.entry_count = n
        for box in (self.cash, self.bank):   # a statement over all time must end on the box's real balance
            self.assertEqual(self.get('finance:cashbox', [box.pk], **{'from': LONG_AGO}).context['closing'], self.bal(box), f'phase {phase}: {box}')
        for c in (self.c1, self.c2):
            self.assertEqual(self.get('finance:customer', [c.pk], **{'from': LONG_AGO}).context['closing'], self.owed(c), f'phase {phase}: {c}')

    def sell(self, customer, vehicle, lines, upto='delivered'):
        """A work order taken through the screens: items typed into the one item box, then the status steps."""
        o = order(self.ws, customer, vehicle, status='received')
        for desc, qty, price in lines:
            self.post('orders:item_add', [o.pk], kind='labor', description=desc, quantity=str(qty), unit_price=str(price))
        steps = ['quoted', 'approved', 'in_progress', 'ready', 'delivered']
        for st in steps[:steps.index(upto) + 1]:
            self.post('orders:set_status', [o.pk], status=st)
        return o

    def invoice(self, o):
        self.post('invoices:create', [o.pk])
        return Invoice.objects.get(order=o)

    def pay(self, inv, amount, method='cash'):
        self.post('invoices:pay', [inv.pk], amount=str(amount), method=method)



class Lifecycle(Base):
    # ── the day ──────────────────────────────────────────────────────────────
    def test_a_full_day_with_every_kind_of_correction(self):
        self.phase0_opening_balances()
        self.phase1_stock_setup()
        self.phase2_purchasing()
        self.phase3_expenses()
        self.phase4_first_sale()
        self.phase5_invoice_correction()
        self.phase6_credit_sale()
        self.phase7_cancelled_job()
        self.phase8_package()
        self.phase9_vouchers()
        self.phase10_stock_corrections()
        self.phase11_staff()
        self.final_reports()

    def phase0_opening_balances(self):
        self.post('finance:cashboxes', pk=self.cash.pk, name='', kind='cash', opening_balance='1000', is_active='on')
        self.post('finance:cashboxes', pk=self.bank.pk, name='', kind='bank', opening_balance='5000', is_active='on')
        self.assertEqual((self.bal(self.cash), self.bal(self.bank)), (1000, 5000))
        self.books(0)

    def phase1_stock_setup(self):
        self.post('inventory:create', name='Brake pads', sku='BP', unit='pc', quantity='10', min_quantity='2', cost='40', price='80')
        self.post('inventory:create', name='Oil', sku='OL', unit='l', quantity='20', min_quantity='5', cost='10', price='25')
        self.assertEqual(StockMovement.objects.filter(reason='opening').count(), 2)
        self.assertEqual(self.get('inventory:report').context['total'], 10 * 40 + 20 * 10)   # 600
        self.books(1)

    def phase2_purchasing(self):
        self.s1 = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        # direct purchase on account: 10 on hand @40 + 10 bought @50 -> 20 @45
        self.post('inventory:move', kind='purchase', part=self.part('Brake pads').pk, quantity='10', unit_cost='50', supplier=self.s1.pk)
        pads = self.part('Brake pads')
        self.assertEqual((pads.quantity, pads.cost, self.sup_owed(self.s1)), (20, D('45.00'), 500))
        # a purchase order received in two parts: 20 @10 + 10 @12 -> 30 @10.67; then 20 more @12 -> 50 @11.20
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=self.s1, status='sent')
        line = PurchaseLine.objects.create(po=po, part=self.part('Oil'), quantity=30, unit_cost=12)
        self.post('inventory:po_update', [po.pk], action='receive', **{f'recv_{line.pk}': '10'})
        oil, po.status = self.part('Oil'), PurchaseOrder.objects.get(pk=po.pk).status
        self.assertEqual((oil.quantity, oil.cost, po.status, self.sup_owed(self.s1)), (30, D('10.67'), 'partial', 500 + 120))
        self.post('inventory:po_update', [po.pk], action='receive', **{f'recv_{line.pk}': '20'})
        oil = self.part('Oil')
        self.assertEqual((oil.quantity, oil.cost, PurchaseOrder.objects.get(pk=po.pk).status, self.sup_owed(self.s1)),
                         (50, D('11.20'), 'received', 500 + 120 + 240))
        self.post('finance:voucher_add', kind='supplier_payment', amount='300', cashbox=self.cash.pk, supplier=self.s1.pk, date=TODAY, note='part payment')
        self.assertEqual((self.bal(self.cash), self.sup_owed(self.s1)), (700, 560))
        self.assertEqual(self.get('inventory:report').context['total'], 20 * 45 + 50 * D('11.20'))   # 1460
        self.books(2)

    def phase3_expenses(self):
        self.post('expenses', category='rent', amount='200', date=TODAY, cashbox=self.cash.pk, note='rent')
        self.post('expenses', category='tools', amount='50', date=TODAY, cashbox=self.cash.pk, note='wrench')
        self.assertEqual(self.bal(self.cash), 450)
        self.post('expense_delete', [Expense.objects.get(category='tools').pk])   # typed twice by mistake
        self.assertEqual(self.bal(self.cash), 500)
        self.assertEqual(Entry.objects.filter(kind='expense', extra='tools').count(), 2)   # entry and reversal stay visible
        self.books(3)

    def phase4_first_sale(self):
        self.o1 = self.sell(self.c1, self.v1, [('Brake service', 1, 100), ('brake pads', 2, 80)])   # typed name links the stock part
        item = self.o1.items.get(description='brake pads')
        self.assertEqual((item.part_id, item.kind, item.unit_cost), (self.part('Brake pads').pk, 'part', D('45.00')))
        self.assertEqual(self.part('Brake pads').quantity, 18)   # left the shelf at delivery
        self.inv1 = self.invoice(self.o1)
        self.assertEqual(self.inv1.total, 260)
        self.pay(self.inv1, 100, 'cash')
        self.pay(self.inv1, 160, 'card')
        self.assertEqual((self.bal(self.cash), self.bal(self.bank), self.owed(self.c1)), (600, 5160, 0))
        r = self.report()
        self.assertEqual((r['revenue'], r['cost'], r['profit'], r['collected']), (260, 90, 170, 260))
        self.books(4)

    def phase5_invoice_correction(self):
        labor, pads = self.o1.items.get(description='Brake service'), self.o1.items.get(description='brake pads')
        edit = {f'q_{labor.pk}': '1', f'p_{labor.pk}': '120', f'q_{pads.pk}': '1', f'p_{pads.pk}': '80', 'discount': '10', 'reason': 'one pad returned'}
        self.post('invoices:edit', [self.inv1.pk], **edit)   # 120 + 80 - 10 = 190 < 260 paid: refused
        self.assertEqual((Invoice.objects.get(pk=self.inv1.pk).total, InvoiceRevision.objects.count(), self.part('Brake pads').quantity), (260, 0, 18))
        card = Payment.objects.get(invoice=self.inv1, method='card')
        self.post('invoices:payment_cancel', [self.inv1.pk, card.pk])   # refund the card payment first
        self.assertEqual((self.bal(self.bank), self.owed(self.c1)), (5000, 160))
        self.post('invoices:edit', [self.inv1.pk], **edit)
        inv = Invoice.objects.get(pk=self.inv1.pk)
        self.assertEqual((inv.total, InvoiceRevision.objects.count()), (190, 1))
        self.assertEqual(self.part('Brake pads').quantity, 19)   # the returned pad is back
        self.assertEqual([(m.reason, m.delta) for m in StockMovement.objects.filter(order=self.o1).order_by('id')], [('order', -2), ('return_in', 1)])
        self.assertEqual(self.owed(self.c1), 90)
        self.assertEqual(list(Entry.objects.filter(invoice=self.inv1, kind='invoice').order_by('id').values_list('customer_amount', flat=True)), [260, -260, 190])
        self.pay(inv, 90, 'card')
        self.assertEqual((self.bal(self.bank), self.owed(self.c1)), (5090, 0))
        r = self.report()
        self.assertEqual((r['revenue'], r['cost'], r['profit'], r['collected']), (190, 45, 145, 190))   # cost: 1 pad @45
        self.assertContains(self.get('invoices:print', [self.inv1.pk]), 'pill partial')   # the printed copy says "revised"
        self.books(5)

    def phase6_credit_sale(self):
        self.o2 = self.sell(self.c2, self.v2, [('Oil change', 1, 50), ('oil', 4, 25)])
        self.inv2 = self.invoice(self.o2)
        self.assertEqual((self.inv2.total, self.part('Oil').quantity, self.owed(self.c2)), (150, 46, 150))
        r = self.report()
        self.assertEqual((r['revenue'], r['cost'], r['profit']), (340, D('89.80'), D('250.20')))   # 45 + 4 oil @11.20
        home = self.get('finance:home').context
        self.assertEqual((home['receivable_total'], [(row[1], row[2]) for row in home['receivables']]), (150, [('Second Customer', 150)]))
        self.assertEqual(self.get('dashboard').context['receivable'], 150)
        self.books(6)

    def phase7_cancelled_job(self):
        o3 = self.sell(self.c1, self.v1, [('Alignment', 1, 80)], upto='in_progress')
        inv3 = self.invoice(o3)
        self.pay(inv3, 50, 'cash')
        self.assertEqual((self.bal(self.cash), self.owed(self.c1)), (650, 30))
        self.post('orders:set_status', [o3.pk], status='cancelled', reason='changed his mind')   # refused while paid
        self.assertEqual(self.owed(self.c1), 30)
        self.post('invoices:payment_cancel', [inv3.pk, Payment.objects.get(invoice=inv3).pk])   # hand the 50 back first
        self.assertEqual((self.bal(self.cash), self.owed(self.c1)), (600, 80))
        self.post('orders:set_status', [o3.pk], status='cancelled', reason='changed his mind')
        self.assertEqual(self.owed(self.c1), 0)
        r = self.report()
        self.assertEqual((r['revenue'], r['cost'], r['profit']), (340, D('89.80'), D('250.20')))   # the cancelled job is not revenue
        self.assertEqual(self.get('dashboard').context['receivable'], 150)                            # nor a receivable
        self.assertEqual(self.get('finance:home').context['receivable_total'], 150)
        self.books(7)

    def phase8_package(self):
        pkg = ServicePackage.objects.create(workshop=self.ws, name='Oil pack', sessions=5, price=300, valid_days=365)
        self.post('customers:package_sell', package=pkg.pk, customer=self.c1.pk, price='300')
        self.assertEqual((self.bal(self.cash), self.report()['packages_sold']), (900, 300))
        self.post('customers:package_cancel', [PackagePurchase.objects.get().pk])
        self.assertEqual((self.bal(self.cash), self.report()['packages_sold']), (600, 0))
        self.assertEqual(Entry.objects.filter(kind='package').count(), 2)
        self.books(8)

    def phase9_vouchers(self):
        v = dict(date=TODAY, note='x')
        self.post('finance:voucher_add', kind='transfer', amount='200', cashbox=self.cash.pk, to_cashbox=self.bank.pk, **v)
        self.post('finance:voucher_add', kind='owner_out', amount='100', cashbox=self.cash.pk, **v)
        self.post('finance:voucher_add', kind='owner_in', amount='50', cashbox=self.cash.pk, **v)
        self.post('finance:voucher_add', kind='income', amount='80', cashbox=self.cash.pk, **v)
        self.assertEqual((self.bal(self.cash), self.bal(self.bank)), (430, 5290))
        self.post('finance:voucher_cancel', [Voucher.objects.get(kind='owner_out').pk])
        self.assertEqual(self.bal(self.cash), 530)
        self.post('finance:voucher_add', kind='transfer', amount='30', cashbox=self.bank.pk, to_cashbox=self.cash.pk, **v)
        back = Voucher.objects.filter(kind='transfer').order_by('-id').first()
        self.post('finance:voucher_cancel', [back.pk])   # both sides of a transfer are reversed
        self.assertEqual((self.bal(self.cash), self.bal(self.bank)), (530, 5290))
        self.post('finance:voucher_cancel', [back.pk])   # twice changes nothing
        self.assertEqual((self.bal(self.cash), self.bal(self.bank)), (530, 5290))
        self.books(9)

    def phase10_stock_corrections(self):
        pads, oil = self.part('Brake pads'), self.part('Oil')
        self.post('inventory:move', kind='damage', part=pads.pk, quantity='1', note='dropped')
        dmg = StockMovement.objects.get(reason='damage')
        self.assertEqual(self.part('Brake pads').quantity, 18)
        self.post('inventory:movement_reverse', [dmg.pk])
        self.assertEqual(self.part('Brake pads').quantity, 19)
        self.post('inventory:move', kind='return_out', part=oil.pk, quantity='2', unit_cost='12', supplier=self.s1.pk)   # credited
        self.assertEqual((self.part('Oil').quantity, self.sup_owed(self.s1)), (44, 560 - 24))
        self.post('inventory:move', kind='return_out', part=oil.pk, quantity='1', unit_cost='12', supplier=self.s1.pk, cashbox=self.cash.pk)   # refunded
        self.assertEqual((self.part('Oil').quantity, self.sup_owed(self.s1), self.bal(self.cash)), (43, 536, 542))
        self.post('inventory:count', **{f'c_{pads.pk}': '17'})
        cnt = StockMovement.objects.get(reason='count')
        self.assertEqual((cnt.delta, self.part('Brake pads').quantity), (-2, 17))
        self.post('inventory:movement_reverse', [cnt.pk])
        self.assertEqual(self.part('Brake pads').quantity, 19)
        self.assertEqual([(m.reason, m.delta) for m in StockMovement.objects.filter(part=self.part('Brake pads')).order_by('id')],
                         [('opening', 10), ('purchase', 10), ('order', -2), ('return_in', 1), ('damage', -1), ('damage', 1), ('count', -2), ('count', 2)])
        movements = self.get('inventory:movements', **{'from': LONG_AGO}).context['items']
        self.assertEqual(sum(1 for m in movements if m.was_reversed), 2)   # the damage and the count
        self.assertEqual(sum(1 for m in movements if m.is_reversal), 2)
        self.assertEqual(self.get('inventory:report').context['total'], 19 * 45 + 43 * D('11.20'))   # 855 + 481.60
        self.books(10)

    def phase11_staff(self):
        self.e1 = Employee.objects.create(workshop=self.ws, name='Monthly Man', pay_type='monthly', rate=3000)
        self.e2 = Employee.objects.create(workshop=self.ws, name='Daily Man', pay_type='daily', rate=100)
        self.post('payroll:advances', employee=self.e1.pk, amount='500', cashbox=self.cash.pk, date=TODAY, note='adv')
        self.post('payroll:incentives', employee=self.e1.pk, kind='bonus', amount='200', description='good month', date=TODAY, payout='with_salary')
        self.post('payroll:incentives', employee=self.e1.pk, kind='deduction', amount='50', description='late', date=TODAY)
        self.assertEqual((self.bal(self.cash), self.emp_bal(self.e1)), (42, -500 + 200 - 50))

        def slip(emp, base, bank, advances=(), incentives=(), **extra):
            self.post('payroll:payslip_new', employee=emp.pk, base=str(base), cashbox=bank.pk, advance=[a.pk for a in advances],
                      incentive=[i.pk for i in incentives], **{'from': TODAY, 'to': TODAY}, **extra)
            return Payslip.objects.filter(employee=emp).order_by('-id').first()

        adv = Advance.objects.get()
        inc = list(Incentive.objects.filter(employee=self.e1))
        s1 = slip(self.e1, 3000, self.bank, [adv], inc)
        self.assertEqual((s1.net, s1.status), (2650, 'draft'))
        self.assertEqual(self.bal(self.bank), 5290)   # a draft moves no money
        self.post('payroll:payslip_pay', [s1.pk])
        self.assertEqual((self.bal(self.bank), self.emp_bal(self.e1)), (5290 - 2650, 0))
        # the second employee: a bonus paid at once, then a day-rate slip that is paid and cancelled
        self.post('payroll:incentives', employee=self.e2.pk, kind='bonus', amount='100', description='quick', date=TODAY, payout='immediate', cashbox=self.bank.pk)
        self.assertEqual((self.bal(self.bank), self.emp_bal(self.e2)), (2540, 0))
        s2 = slip(self.e2, 1000, self.bank, units='10')
        self.post('payroll:payslip_pay', [s2.pk])
        self.assertEqual(self.bal(self.bank), 1540)
        self.post('payroll:payslip_cancel', [s2.pk])
        self.assertEqual((self.bal(self.bank), self.emp_bal(self.e2)), (2540, 0))
        self.post('payroll:incentive_cancel', [Incentive.objects.get(employee=self.e2).pk])
        self.assertEqual((self.bal(self.bank), self.emp_bal(self.e2)), (2640, 0))
        self.books(11)
        # cancel the first slip: his advance, bonus and deduction are outstanding again, then pay it again
        self.post('payroll:payslip_cancel', [s1.pk])
        self.assertEqual((self.bal(self.bank), self.emp_bal(self.e1)), (5290, -500 + 200 - 50))
        self.assertEqual((Advance.objects.get().status, {i.status for i in Incentive.objects.filter(employee=self.e1)}), ('pending', {'pending'}))
        s1b = slip(self.e1, 3000, self.bank, [Advance.objects.get()], list(Incentive.objects.filter(employee=self.e1)))
        self.post('payroll:payslip_pay', [s1b.pk])
        self.assertEqual((self.bal(self.cash), self.bal(self.bank), self.emp_bal(self.e1)), (42, 2640, 0))
        self.books(12)

    def final_reports(self):
        # nothing is left outstanding but the credit sale and the supplier balance
        self.assertEqual((self.owed(self.c1), self.owed(self.c2), self.sup_owed(self.s1), self.emp_bal(self.e1), self.emp_bal(self.e2)), (0, 150, 536, 0, 0))
        r = self.report()
        self.assertEqual((r['revenue'], r['cost'], r['expenses'], r['payroll'], r['packages_sold']), (340, D('89.80'), 200, 3150, 0))
        self.assertEqual(r['net'], 340 - D('89.80') - 200 - 3150)   # -3099.80
        pr = self.get('payroll:report').context
        m = pr['months'][0]
        self.assertEqual((m['salary'], m['bonus'], m['deduction'], m['cost'], m['revenue']), (3000, 200, 50, 3150, 340))
        self.assertEqual(pr['total'], 3150)
        home = self.get('finance:home').context
        self.assertEqual((home['total_in'], home['total_out'], home['net']), (332, 3650, 332 - 3650))
        self.assertEqual(home['cash_total'], 42 + 2640)
        self.assertEqual(home['cash_total'] - (1000 + 5000), home['net'])   # the month's cash flow explains the change in cash
        self.assertEqual((home['receivable_total'], home['payable_total']), (150, 536))
        self.assertEqual(self.get('dashboard').context['receivable'], 150)
        for pk, closing in ((self.s1.pk, 536),):
            self.assertEqual(self.get('finance:supplier', [pk], **{'from': LONG_AGO}).context['closing'], closing)
        for emp in (self.e1, self.e2):
            self.assertEqual(self.get('finance:employee', [emp.pk], **{'from': LONG_AGO}).context['closing'], 0)
        # every screen still renders with all of this behind it
        for name, args in [('dashboard', []), ('invoices:list', []), ('invoices:detail', [self.inv1.pk]), ('orders:list', []), ('orders:detail', [self.o1.pk]),
                           ('inventory:list', []), ('inventory:movements', []), ('inventory:count', []), ('inventory:po_list', []),
                           ('inventory:history', [self.part('Oil').pk]), ('finance:entries', []), ('finance:cashboxes', []),
                           ('payroll:home', []), ('payroll:advances', []), ('payroll:incentives', []), ('payroll:payslips', []),
                           ('payroll:technicians', []), ('customers:list', []), ('customers:packages', []), ('expenses', []),
                           ('reports:overview', []), ('payroll:report', [])]:
            self.get(name, args)
        self.books('final')


class AfterDeliveryAndAcrossMonths(Base):
    """What happens to stock, ledger and reports when a job is undone after the parts left the shelf, when an
    invoiced quote loses a line, and when money moves in a different month from the invoice."""

    def part_with_stock(self, qty=10, cost=40, price=80):
        self.post('inventory:create', name='Brake pads', sku='BP', unit='pc', quantity=str(qty), min_quantity='2', cost=str(cost), price=str(price))
        return self.part('Brake pads')

    def test_cancelling_a_delivered_order_needs_a_refund_and_is_final(self):
        pads = self.part_with_stock()
        o = self.sell(self.c1, self.v1, [('Fitting', 1, 100), ('brake pads', 2, 80)])
        inv = self.invoice(o)
        self.pay(inv, 100, 'cash')
        self.assertEqual((self.part('Brake pads').quantity, self.owed(self.c1)), (8, 160))
        self.books('delivered')
        self.post('orders:set_status', [o.pk], status='cancelled', reason='wrong car')     # refused: money is on it
        self.assertEqual((self.part('Brake pads').quantity, WorkOrder.objects.get(pk=o.pk).status), (8, 'delivered'))
        self.post('invoices:refund', [inv.pk], amount='100', cashbox=str(self.cash.pk))
        self.assertEqual(self.owed(self.c1), 260)
        self.post('orders:set_status', [o.pk], status='cancelled')                         # refused: no reason
        self.assertEqual(WorkOrder.objects.get(pk=o.pk).status, 'delivered')
        self.post('orders:set_status', [o.pk], status='cancelled', reason='wrong car')
        self.assertEqual(self.part('Brake pads').quantity, 10, 'the parts must go back on the shelf')
        self.assertEqual([(m.reason, m.delta) for m in StockMovement.objects.filter(order=o).order_by('id')], [('order', -2), ('return_in', 2)])
        self.assertEqual(self.owed(self.c1), 0)
        r = self.report()
        self.assertEqual((r['revenue'], r['cost']), (0, 0))
        self.books('cancelled')
        for status in ('received', 'delivered'):                                          # final
            self.post('orders:set_status', [o.pk], status=status)
        self.assertEqual((WorkOrder.objects.get(pk=o.pk).status, self.part('Brake pads').quantity), ('cancelled', 10))
        self.books('stays cancelled')

    def test_an_edit_after_a_cancel_and_redeliver_still_balances_stock(self):
        self.part_with_stock()
        o = self.sell(self.c1, self.v1, [('brake pads', 3, 80)])
        inv = self.invoice(o)
        self.post('orders:set_status', [o.pk], status='cancelled')
        self.post('orders:set_status', [o.pk], status='delivered')
        item = o.items.get()
        self.post('invoices:edit', [inv.pk], **{f'q_{item.pk}': '1', f'p_{item.pk}': '80', 'discount': '0', 'reason': 'only one used'})
        self.assertEqual(self.part('Brake pads').quantity, 9)
        self.books('edited')

    def test_an_invoiced_order_takes_no_line_changes_from_the_order_page(self):
        o = order(self.ws, self.c1, self.v1, status='received')
        for desc, price in (('Diagnosis', 50), ('Wash', 30)):
            self.post('orders:item_add', [o.pk], kind='labor', description=desc, quantity='1', unit_price=str(price))
        self.post('orders:set_status', [o.pk], status='approved')
        inv = self.invoice(o)
        self.assertEqual(self.owed(self.c1), 80)
        self.post('orders:item_delete', [o.pk, o.items.get(description='Wash').pk])
        self.post('orders:item_add', [o.pk], kind='labor', description='Extra', quantity='1', unit_price='500')
        self.post('orders:set_status', [o.pk], status='received')               # no way back either
        o.refresh_from_db()
        self.assertEqual((Invoice.objects.get(pk=inv.pk).total, self.owed(self.c1), o.status), (80, 80, 'approved'))
        self.books('refused')

    def test_money_in_another_month_lands_in_that_month(self):
        today = timezone.localdate()
        last = today.replace(day=1) - timezone.timedelta(days=1)
        stamp = timezone.make_aware(timezone.datetime(last.year, last.month, min(last.day, 15), 12, 0))
        o = order(self.ws, self.c1, self.v1, status='delivered')
        from apps.workorders.models import WorkOrderItem
        WorkOrderItem.objects.create(order=o, kind='labor', description='Job', quantity=1, unit_price=200, unit_cost=0)
        inv = Invoice.objects.create(workshop=self.ws, order=o, issued_at=stamp)
        Payment.objects.create(invoice=inv, amount=120, method='cash', paid_at=stamp)
        self.pay(inv, 80, 'cash')   # the rest arrives this month
        last_m, this_m = f'{last:%Y-%m}', f'{today:%Y-%m}'
        a, b = self.get('reports:overview', month=last_m).context, self.get('reports:overview', month=this_m).context
        self.assertEqual((a['revenue'], a['collected'], b['revenue'], b['collected']), (200, 120, 0, 80))
        first = today.replace(day=1).isoformat()
        st = self.get('finance:customer', [self.c1.pk], **{'from': first}).context
        self.assertEqual((st['opening'], st['closing']), (80, 0))   # 200 invoiced - 120 paid last month, then 80 paid
        self.assertEqual([row['e'].kind for row in st['rows']], ['payment'])
        cb = self.get('finance:cashbox', [self.cash.pk], **{'from': first}).context
        self.assertEqual((cb['opening'], cb['closing']), (120, 200))
        self.assertEqual((self.get('finance:home', month=last_m).context['total_in'], self.get('finance:home', month=this_m).context['total_in']), (120, 80))
        self.assertEqual(self.get('payroll:report', month=this_m).context['months'][1]['month'].month, last.month)
        self.books('months')


class CustomerFacingPages(Base):
    """The pages the customer sees (QR verification, tracking) and the printed copy must follow edits and cancellations."""

    def setUp(self):
        super().setUp()
        self.o = self.sell(self.c1, self.v1, [('Labour A', 1, 100), ('Labour B', 1, 60)])
        self.inv = self.invoice(self.o)
        self.pay(self.inv, 50, 'cash')
        self.client.logout()   # the customer is not signed in

    def page(self, url_name, args):
        r = self.client.get(reverse(url_name, args=args))
        self.assertEqual(r.status_code, 200)
        return r.content.decode()

    def staff(self):
        self.client.login(username='o_A', password='pass123')

    def test_verification_page_shows_the_current_total_and_what_is_left(self):
        html = self.page('verify_invoice', [self.inv.token])
        self.assertIn('160', html)
        self.assertIn('110', html)   # 160 - 50 paid
        self.staff()
        labor = self.o.items.get(description='Labour A')
        self.post('invoices:edit', [self.inv.pk], **{f'q_{labor.pk}': '1', f'p_{labor.pk}': '120', f'q_{self.o.items.get(description="Labour B").pk}': '1',
                                                    f'p_{self.o.items.get(description="Labour B").pk}': '60', 'discount': '0', 'reason': 'price fix'})
        self.client.logout()
        html = self.page('verify_invoice', [self.inv.token])
        self.assertIn('180', html)
        self.assertIn('130', html)   # 180 - 50 paid
        self.assertNotIn('>160<', html)

    def test_a_cancelled_jobs_invoice_is_void_for_the_customer_and_closed_to_payments(self):
        self.staff()
        self.post('invoices:refund', [self.inv.pk], amount='50', cashbox=str(self.cash.pk))
        self.post('orders:set_status', [self.o.pk], status='cancelled', reason='wrong invoice')
        self.client.logout()
        html = self.page('verify_invoice', [self.inv.token])
        self.assertIn('فاتورة ملغاة', html)
        self.assertNotIn('فاتورة صحيحة', html)
        self.assertNotIn('110', html)   # no balance to pay
        self.staff()
        before = Payment.objects.count()
        self.post('invoices:pay', [self.inv.pk], amount='10', method='cash')
        self.assertEqual(Payment.objects.count(), before)   # refused
        self.assertContains(self.get('invoices:detail', [self.inv.pk]), 'غير سارية')
        self.assertContains(self.get('invoices:list'), 'badge cancelled')
        self.assertContains(self.get('invoices:print', [self.inv.pk]), 'pill cancelled')
        self.books('void')

    def test_tracking_page_follows_the_quote(self):
        html = self.page('track', [self.o.token])
        self.assertIn('Labour A', html)
        self.assertIn('160', html)
