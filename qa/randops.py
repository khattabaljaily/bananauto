"""Hundreds of random operations through the real pages (valid, invalid, out of order), reconciled after every step
against equations written here from the DOCUMENTS (not from the ledger the system keeps about itself)."""
import random, sys
from collections import defaultdict
from qa import *
from django.db.models import Sum
from apps.accounts.models import LoginFailure
SEED = int(sys.argv[1]); N = int(sys.argv[2]); R = random.Random(SEED)
LoginFailure.objects.all().delete()
name = f'ورشة عشوائية {SEED}'; user = f'rnd{SEED}'
w = Web(); w.get('/register/'); w.post('/register/', {'workshop_name':name,'username':user,'password1':'Strong-pass-77','password2':'Strong-pass-77'}); fresh()
Workshop.objects.filter(name=name).update(approved=True); ws = Workshop.objects.get(name=name); b = Web().login(user,'Strong-pass-77')
today = '2026-11-30'
b.get('/finance/cashboxes/'); fresh()
for bx in Cashbox.objects.filter(workshop=ws): b.post('/finance/vouchers/add/', {'kind':'owner_in','amount':'3000','date':'2026-11-30','cashbox':bx.pk})
b.post('/inventory/suppliers/new/', {'name':'مورد','phone':'1'})
for i in range(4): b.post('/inventory/new/', {'name':f'p{i}','unit':'pc','quantity':str(R.randint(0,8)),'min_quantity':'2','cost':str(R.randint(5,50)),'price':str(R.randint(60,90)),'supplier':''})
b.post('/customers/new/', {'name':'c','phone':'2'}); fresh(); cu = Customer.objects.get(workshop=ws)
b.post(f'/customers/{cu.pk}/vehicles/new/', {'plate':f'R{SEED}','make':'a','model':'b'}); fresh(); v = Vehicle.objects.get(workshop=ws); sup = Supplier.objects.get(workshop=ws)
b.post('/staff/employees/new/', {'name':'e','pay_type':'monthly','rate':'500','is_active':'on','access':'none'}); fresh(); emp = Employee.objects.get(workshop=ws)
b.post('/customers/packages/', {'name':'k','price':'90','sessions':'3','valid_days':'30'}); fresh(); pkg = ServicePackage.objects.get(workshop=ws); b.get('/finance/cashboxes/'); fresh()
boxes = {x.kind: x for x in Cashbox.objects.filter(workshop=ws)}
pick = lambda q: (lambda l: R.choice(l) if l else None)(list(q))
amt = lambda hi=400: R.choice([str(R.randint(1,hi)), str(R.randint(1,hi)), f'{R.randint(1,hi)}.{R.randint(0,99):02d}', '0', '-5', '999999'])
def P(): fresh(); return pick(Part.objects.filter(workshop=ws))
def O(): fresh(); l = list(WorkOrder.objects.filter(workshop=ws).order_by('-pk')[:3]) if R.random()<.85 else list(WorkOrder.objects.filter(workshop=ws)); return R.choice(l) if l else None
def I(): fresh(); return pick(Invoice.objects.filter(workshop=ws))
def op_new(): b.post('/orders/new/', {'vehicle':v.pk,'complaint':'r'})
def op_line():
    o = O(); p = P()
    if not o: return
    if R.random()<.6: b.post(f'/orders/{o.pk}/items/add/', {'kind':'part','part':p.pk,'description':p.name,'quantity':str(R.randint(1,4)),'unit_price':str(p.price)})
    else: b.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','part':'','description':'l','quantity':'1','unit_price':amt()})
def op_line2():   # the same part on two lines of one order
    o = O(); p = P()
    if o:
        for _ in range(2): b.post(f'/orders/{o.pk}/items/add/', {'kind':'part','part':p.pk,'description':p.name,'quantity':str(R.randint(1,3)),'unit_price':'70'})
def op_unline():
    o = O(); it = o and pick(o.items.all())
    if it: b.post(f'/orders/{o.pk}/items/{it.pk}/delete/')
def op_status():
    o = O()
    if o:
        flow_ = {'received':'quoted','quoted':'approved','approved':'in_progress','in_progress':'ready','ready':'delivered'}
        to = flow_.get(o.status) if R.random()<.7 else R.choice(['received','quoted','approved','in_progress','ready','delivered','cancelled'])
        if to: b.post(f'/orders/{o.pk}/status/', {'status':to,'reason':R.choice(['','سبب تجربة'])})
def op_invoice():
    fresh(); ready = pick(WorkOrder.objects.filter(workshop=ws, invoice__isnull=True, status__in=('approved','in_progress','ready','delivered'), items__isnull=False).distinct())
    o = ready if ready and R.random()<.9 else O()
    o and b.post(f'/invoices/from-order/{o.pk}/')
def op_pay():
    fresh(); due = [x for x in Invoice.objects.filter(workshop=ws) if x.balance > 0]
    i = R.choice(due) if due and R.random()<.85 else I(); i and b.post(f'/invoices/{i.pk}/pay/', {'amount':R.choice([str(max(i.balance,0)), amt()]),'method':R.choice(['cash','card','transfer'])})
def op_refund():
    i = I(); i and b.post(f'/invoices/{i.pk}/refund/', {'amount':R.choice([str(i.paid), amt()]),'cashbox':R.choice(list(boxes.values())).pk})
def op_uncash():
    i = I(); p = i and pick(i.payments.all())
    if p: b.post(f'/invoices/{i.pk}/payments/{p.pk}/cancel/')
def op_editinv():
    i = I()
    if not i: return
    d = {'discount':R.choice(['0','0','5','100000']),'reason':'تعديل تجربة','new-kind':'labor','new-quantity':'1','new-unit_price':''}
    for it in i.order.items.all():
        d[f'q_{it.pk}'] = R.choice([str(it.quantity), str(R.randint(1,5))]); d[f'p_{it.pk}'] = R.choice([str(it.unit_price), str(R.randint(1,100))])
        if R.random()<.15: d[f'rm_{it.pk}'] = 'on'
    b.post(f'/invoices/{i.pk}/edit/', d)
def op_buy():
    p = P(); b.post('/inventory/move/', {'kind':R.choice(['purchase','purchase','damage','return_out','return_in']),'part':p.pk,'quantity':str(R.randint(1,6)),'unit_cost':str(R.randint(5,40)),'supplier':R.choice([sup.pk,'']),'cashbox':R.choice(['',boxes['cash'].pk]),'note':''})
def op_reverse():
    fresh(); m = pick(StockMovement.objects.filter(part__workshop=ws)); m and b.post(f'/inventory/movements/{m.pk}/reverse/')
def op_count():
    p = P(); b.post('/inventory/count/', {f'c_{p.pk}':str(R.randint(0,8)), f'count_{p.pk}':str(R.randint(0,8)), f'actual_{p.pk}':str(R.randint(0,8)), 'note':''})
def op_po():
    b.post('/inventory/orders/from-low/'); fresh(); po = pick(PurchaseOrder.objects.filter(workshop=ws).exclude(status__in=('received','cancelled')))
    if po:
        b.post(f'/inventory/orders/{po.pk}/update/', dict({'action':'save','supplier':sup.pk,'note':''}, **{f'qty_{l.pk}':str(l.quantity) for l in po.lines.all()}, **{f'cost_{l.pk}':str(l.unit_cost) for l in po.lines.all()}))
        b.post(f'/inventory/orders/{po.pk}/update/', dict({'action':R.choice(['send','receive','receive','cancel'])}, **{f'recv_{l.pk}':str(R.choice([l.remaining,1])) for l in po.lines.all()}))
def op_expense(): b.post('/expenses/', {'category':'rent','amount':amt(),'date':R.choice([today,today,'2026-10-10','2030-01-01']),'cashbox':R.choice(list(boxes.values())).pk})
def op_unexpense():
    fresh(); e = pick(Expense.objects.filter(workshop=ws)); e and b.post(f'/expenses/{e.pk}/delete/')
def op_voucher():
    k = R.choice(['income','owner_in','owner_in','owner_out','supplier_payment','transfer']); a, c = R.sample(list(boxes.values()),2)
    b.post('/finance/vouchers/add/', {'kind':k,'amount':amt(),'date':today,'cashbox':a.pk,'to_cashbox':c.pk,'supplier':sup.pk})
def op_unvoucher():
    fresh(); x = pick(Voucher.objects.filter(workshop=ws, cancelled_at__isnull=True)); x and b.post(f'/finance/vouchers/{x.pk}/cancel/')
def op_package():
    b.post('/customers/packages/sell/', {'package':pkg.pk,'customer':cu.pk,'price':R.choice(['90','10'])})
    o = O(); fresh(); buy = pick(PackagePurchase.objects.filter(workshop=ws))
    if o and buy and R.random()<.6: b.post(f'/orders/{o.pk}/packages/{buy.pk}/use/')
def op_unpackage():
    fresh(); x = pick(PackagePurchase.objects.filter(workshop=ws)); x and b.post(f'/customers/packages/{x.pk}/cancel/')
def op_advance(): b.post('/staff/advances/', {'employee':emp.pk,'amount':amt(100),'cashbox':boxes['cash'].pk,'date':today})
def op_unadvance():
    fresh(); x = pick(Advance.objects.filter(workshop=ws)); x and b.post(f'/staff/advances/{x.pk}/cancel/')
def op_slip():
    m = R.randint(1,11); fresh()
    d = {'employee':emp.pk,'from':f'2026-{m:02d}-01','to':f'2026-{m:02d}-28','base':R.choice(['500','0','100']),'cashbox':boxes['cash'].pk}
    for a in Advance.objects.filter(workshop=ws,status='pending'): d.setdefault('advances',[]).append(a.pk)
    b.post('/staff/payslips/new/', d); fresh(); s = pick(Payslip.objects.filter(workshop=ws))
    if s: b.post(f'/staff/payslips/{s.pk}/{R.choice(["pay","pay","cancel","delete"])}/')
OPS = [(op_new,3),(op_line,10),(op_line2,3),(op_unline,4),(op_status,30),(op_invoice,10),(op_pay,14),(op_refund,4),(op_uncash,2),(op_editinv,5),(op_buy,10),(op_reverse,4),(op_po,4),(op_expense,5),(op_unexpense,2),(op_voucher,9),(op_unvoucher,2),(op_package,3),(op_unpackage,1),(op_advance,3),(op_unadvance,2),(op_slip,3)]
def problems():
    fresh(); bad = []
    for p in Part.objects.filter(workshop=ws):
        s = p.movements.aggregate(s=Sum('delta'))['s'] or D(0)
        if s != p.quantity or p.quantity < 0: bad.append(f'part {p.name}: qty {p.quantity} movements {s}')
    for o in WorkOrder.objects.filter(workshop=ws):
        used = defaultdict(D); need = defaultdict(D)
        for m in StockMovement.objects.filter(order=o): used[m.part_id] -= m.delta
        if o.status == 'delivered':
            for it in o.items.all():
                if it.part_id and it.approval == 'approved': need[it.part_id] += it.quantity
        for k in set(used)|set(need):
            if used[k] != need[k]: bad.append(f'order #{o.number} {o.status}: part {k} took {used[k]} expected {need[k]}')
    for i in Invoice.objects.filter(workshop=ws).select_related('order'):
        paid = i.payments.aggregate(s=Sum('amount'))['s'] or D(0)
        if paid != i.paid: bad.append(f'invoice #{i.number} paid {i.paid} payments {paid}')
        if i.order.status != 'cancelled':
            total = sum((x.total for x in i.order.items.all() if x.approval=='approved'), D(0)) - i.discount
            if abs(total - i.total) > D('0.005'): bad.append(f'invoice #{i.number} total {i.total} lines {total}')
            if paid > i.total or paid < 0: bad.append(f'invoice #{i.number} paid {paid} of {i.total}')
        elif paid: bad.append(f'cancelled invoice #{i.number} still holds {paid}')
    S = lambda q, f: q.aggregate(s=Sum(f))['s'] or D(0)
    moves = list(StockMovement.objects.filter(part__workshop=ws).select_related('reverses'))
    cash = (S(Cashbox.objects.filter(workshop=ws),'opening_balance') + S(Payment.objects.filter(invoice__workshop=ws),'amount') + S(PackagePurchase.objects.filter(workshop=ws),'price_paid')
            - S(Expense.objects.filter(workshop=ws),'amount') - S(Advance.objects.filter(workshop=ws).exclude(status='cancelled'),'amount')
            - sum((s.net for s in Payslip.objects.filter(workshop=ws,status='paid')), D(0))
            - sum((m.delta*(m.unit_cost or 0) for m in moves if m.cashbox_id), D(0)))
    owed = sum((m.delta*(m.unit_cost or 0) for m in moves if m.supplier_id and not m.cashbox_id and (m.reason in ('purchase','receive','return_out') or (m.reverses and m.reverses.reason in ('purchase','return_out')))), D(0))
    for x in Voucher.objects.filter(workshop=ws, cancelled_at__isnull=True):
        cash += {'income':1,'owner_in':1,'owner_out':-1,'supplier_payment':-1,'transfer':0}[x.kind]*x.amount
        if x.kind == 'supplier_payment': owed -= x.amount
    ledger = S(Entry.objects.filter(workshop=ws),'cash'); sledger = S(Entry.objects.filter(workshop=ws),'supplier_amount')
    if abs(ledger-cash) > D('0.02'): bad.append(f'cash: ledger {ledger} documents {cash}')
    if abs(sledger-owed) > D('0.02'): bad.append(f'supplier: ledger {sledger} documents {owed}')
    for x in Cashbox.objects.filter(workshop=ws):
        if x.balance < 0: bad.append(f'cash box {x} negative {x.balance}')
    a, _w = audit(ws); bad += ['audit: '+str(m) for m in a]
    return bad
if __import__('os').environ.get('MONEY'):   # money only: invoices ready from the start, then pay / refund / cancel / edit at random
    for _n in range(8):
        b.post('/orders/new/', {'vehicle':v.pk,'complaint':'m'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
        for _l in range(2): b.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','part':'','description':'l','quantity':'1','unit_price':str(R.randint(50,400))})
        approve(b, o); b.post(f'/invoices/from-order/{o.pk}/')
    OPS = [(op_pay,30),(op_refund,20),(op_uncash,18),(op_editinv,18),(op_status,6),(op_voucher,5),(op_invoice,1),(op_line,2)]
    def op_status_m():
        i = I(); i and b.post(f'/orders/{i.order_id}/status/', {'status':R.choice(['in_progress','ready','delivered','delivered','cancelled']),'reason':'سبب تجربة'})
    OPS = [(op_status_m if o is op_status else o, n) for o, n in OPS]
history = []
for step in range(N):
    op = R.choices([o for o,_ in OPS], [n for _,n in OPS])[0]; history.append(op.__name__)
    op()
    bad = problems()
    if bad: print(f'FAIL seed={SEED} step={step} after {op.__name__}; last ops {history[-8:]}'); [print('  ',x) for x in bad[:12]]; sys.exit(1)
fresh()
st = {}
for o in WorkOrder.objects.filter(workshop=ws): st[o.status]=st.get(o.status,0)+1
print(f'seed={SEED}: {N} operations reconciled. orders {st} invoices {Invoice.objects.filter(workshop=ws).count()} payments {Payment.objects.filter(invoice__workshop=ws).count()} moves {StockMovement.objects.filter(part__workshop=ws).count()} revisions {__import__('apps.billing.models',fromlist=['x']).InvoiceRevision.objects.filter(invoice__workshop=ws).count()} refunds-now {Payment.objects.filter(invoice__workshop=ws, amount__lt=0).count()} slips {Payslip.objects.filter(workshop=ws).count()} vouchers {Voucher.objects.filter(workshop=ws).count()}')
