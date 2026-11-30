from qa import *
ws = Workshop.objects.get(name='ورشة المراجعة'); cu = Customer.objects.get(workshop=ws); v = Vehicle.objects.get(workshop=ws)
boss = Web().login('boss','Strong-pass-77'); desk = Web().login('desk','Strong-pass-77'); tech = Web().login('tech','Strong-pass-77')
def new_invoice(price='1000', st=None):
    boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'دفع'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
    boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':'خدمة','quantity':'1','unit_price':price,'part':''})
    for s in (('quoted','approved') if st is None else st):
        boss.post(f'/orders/{o.pk}/status/', {'status':s})
    boss.post(f'/invoices/from-order/{o.pk}/'); fresh(); return o, Invoice.objects.filter(order=o).first()
def st(inv):
    fresh(); inv = Invoice.objects.get(pk=inv.pk); return f'total={inv.total} paid={inv.paid} bal={inv.balance} n={inv.payments.count()}'
print('== invoice on a just-received order (no approval)'); o, inv = new_invoice(st=()); print('  created:', bool(inv))
print('== bad amounts'); o, inv = new_invoice()
for a in ('0','-50','1000.01','abc','NaN','Infinity','1e3','0.001','10.555'):
    c,h = boss.post(f'/invoices/{inv.pk}/pay/', {'amount':a,'method':'cash'}); print(f'  amount={a!r:12} http={c} {st(inv)} {msgs(h)[:1]}')
fresh(); Payment.objects.filter(invoice=inv).delete()
print('== method card but cash box chosen')
fresh(); cb = Cashbox.objects.filter(workshop=ws, kind='cash').first()
boss.post(f'/invoices/{inv.pk}/pay/', {'amount':'10','method':'card','cashbox':cb.pk}); print('  ', st(inv), cash(ws))
fresh(); Payment.objects.filter(invoice=inv).delete()
def race(n, fn_maker):
    return parallel([fn_maker() for _ in range(n)])
def pay_fn(inv, amt):
    def mk():
        w = Web().login('boss','Strong-pass-77'); w.get(f'/invoices/{inv.pk}/')
        return lambda: w.post(f'/invoices/{inv.pk}/pay/', {'amount':amt,'method':'cash'})[0]
    return mk
print('== DOUBLE CLICK: 6 simultaneous FULL payments on 1000')
o, inv = new_invoice(); print('  codes', race(6, pay_fn(inv,'1000'))); print('  ', st(inv))
print('== 6 simultaneous partial 400 on 1000')
o, inv = new_invoice(); print('  codes', race(6, pay_fn(inv,'400'))); print('  ', st(inv))
print('== sequential double submit of a partial payment')
o, inv = new_invoice()
for _ in range(2): boss.post(f'/invoices/{inv.pk}/pay/', {'amount':'300','method':'cash'})
print('  ', st(inv))
print('== 6 simultaneous "issue invoice" on one order')
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'فاتورة مكررة'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':'خ','quantity':'1','unit_price':'5','part':''})
for s in ('quoted','approved'): boss.post(f'/orders/{o.pk}/status/', {'status':s})
def mk():
    w = Web().login('boss','Strong-pass-77'); w.get('/'); return lambda: w.post(f'/invoices/from-order/{o.pk}/')[0]
print('  codes', race(6, mk)); fresh(); print('  invoices', Invoice.objects.filter(order=o).count())
print('== 8 simultaneous new orders (numbering)')
def mk2():
    w = Web().login('boss','Strong-pass-77'); w.get('/orders/new/'); return lambda: w.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'ترقيم'})[0]
print('  codes', race(8, mk2))
print('== line values on an order')
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'قيم'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
for q,pr in (('-1','100'),('0','100'),('1','-100'),('1','99999999'),('99999999','1'),('1','NaN'),('0.001','1000')):
    c,h = boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':f'q{q} p{pr}','quantity':q,'unit_price':pr,'part':''})
    fresh(); i = o.items.filter(description=f'q{q} p{pr}').first(); print(f'  qty={q} price={pr} http={c} saved={None if not i else (str(i.quantity), str(i.unit_price))}')
print('books', books(ws))
