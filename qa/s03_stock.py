from qa import *
from django.db.models import Sum
ws = Workshop.objects.get(name='ورشة المراجعة'); v = Vehicle.objects.get(workshop=ws)
boss = Web().login('boss','Strong-pass-77'); desk = Web().login('desk','Strong-pass-77')
def P(n): fresh(); return Part.objects.get(workshop=ws, name=n)
def sup_bal(s):
    fresh(); return Entry.objects.filter(supplier=s).aggregate(x=Sum('supplier_amount'))['x'] or D(0)
def new_part(name, qty='10', cost='10', price='20', sup='', **kw):
    c,h = boss.post('/inventory/new/', {'name':name,'unit':'pc','quantity':qty,'min_quantity':'2','cost':cost,'price':price,'supplier':sup}); fresh(); return c, msgs(h), Part.objects.filter(workshop=ws,name=name).first()
fresh(); sup = Supplier.objects.get(workshop=ws); box = Cashbox.objects.filter(workshop=ws,kind='cash').first()
print('== part form values')
for n,kw in (('neg-qty',dict(qty='-5')),('neg-cost',dict(cost='-10')),('neg-price',dict(price='-1')),('dup',{}),('dup',{})):
    c,m,p = new_part(n,**kw); print(' ',n, 'saved', p and (str(p.quantity),str(p.cost),str(p.price)), 'count', Part.objects.filter(workshop=ws,name=n).count())
c,m,p = new_part('تكلفة', qty='100', cost='10')
c,h = boss.post(f'/inventory/{p.pk}/edit/', {'name':'تكلفة','unit':'pc','min_quantity':'2','cost':'999','price':'20','supplier':''}); p = P('تكلفة')
print('  edit avg cost 10->999 saved cost', p.cost, 'moves', p.movements.count(), 'value', p.value)
print('== manual moves')
def move(kind, p, qty, cost='', s='', bx='', w=boss):
    c,h = w.post('/inventory/move/', {'kind':kind,'part':p.pk,'quantity':qty,'unit_cost':cost,'supplier':s,'cashbox':bx,'note':''}); return c, msgs(h)[:1]
for q,cost in (('NaN','10'),('Infinity','10'),('5','NaN'),('5','Infinity'),('-3','10'),('0.001','10'),('5','0'),('99999999999','1')):
    before=P('فلتر زيت'); r = move('purchase', before, q, cost, sup.pk); a=P('فلتر زيت'); print(f'  qty={q} cost={cost} -> http={r[0]} qty {before.quantity}->{a.quantity} cost {before.cost}->{a.cost} {r[1]}')
c,m,x = new_part('سباق', qty='0', cost='10')
print('== 10 simultaneous purchases of 1 unit (expect +10)')
def mk(path, data):
    def f():
        w = Web().login('boss','Strong-pass-77'); w.get('/inventory/move/'); return lambda: w.post(path, data)[0]
    return f()
fns = [mk('/inventory/move/', {'kind':'purchase','part':x.pk,'quantity':'1','unit_cost':'10','supplier':sup.pk,'cashbox':'','note':''}) for _ in range(10)]
s0 = sup_bal(sup); print('  codes', parallel(fns)); x=P('سباق'); print('  on hand', x.quantity, 'sum of movements', x.movements.aggregate(s=Sum('delta'))['s'], 'supplier owed +', sup_bal(sup)-s0)
print('== reverse a purchase after stock was used (may go negative)')
c,m,y = new_part('عكس', qty='0', cost='10'); move('purchase', y, '5', '10', sup.pk); move('damage', P('عكس'), '5'); fresh()
mv = StockMovement.objects.get(part=y, reason='purchase'); c,h = boss.post(f'/inventory/movements/{mv.pk}/reverse/'); print('  on hand', P('عكس').quantity, msgs(h)[:1])
print('== 5 simultaneous reversals of one movement')
c,m,z = new_part('عكس-سباق', qty='0', cost='10'); move('purchase', z, '5', '10', sup.pk); fresh(); mv = StockMovement.objects.get(part=z, reason='purchase')
s0 = sup_bal(sup); print('  codes', parallel([mk(f'/inventory/movements/{mv.pk}/reverse/', {}) for _ in range(5)])); fresh(); print('  reversals', mv.reversals.count(), 'on hand', P('عكس-سباق').quantity, 'supplier delta', sup_bal(sup)-s0)
print('== purchase order WITHOUT supplier')
c,m,n = new_part('بلا-مورد', qty='0', cost='50')
boss.post('/inventory/orders/from-low/'); fresh(); po = PurchaseOrder.objects.filter(workshop=ws, supplier__isnull=True, lines__part=n).first(); print('  draft w/o supplier', bool(po))
boss.post(f'/inventory/orders/{po.pk}/update/', {'action':'send'})
e0 = Entry.objects.filter(workshop=ws).count(); c,h = boss.post(f'/inventory/orders/{po.pk}/update/', {'action':'receive'}); fresh(); po.refresh_from_db()
print('  status', po.status, 'part qty', P('بلا-مورد').quantity, 'ledger entries added', Entry.objects.filter(workshop=ws).count()-e0, msgs(h)[:1])
print('== PO receive: 6 simultaneous')
c,m,r = new_part('طلب', qty='0', cost='30', sup=sup.pk)
boss.post('/inventory/orders/from-low/'); fresh(); po = PurchaseOrder.objects.filter(workshop=ws, lines__part=r).first(); line = po.lines.get(part=r)
boss.post(f'/inventory/orders/{po.pk}/update/', {'action':'send'}); s0 = sup_bal(sup)
print('  ordered', line.quantity, 'codes', parallel([mk(f'/inventory/orders/{po.pk}/update/', {'action':'receive'}) for _ in range(6)]))
fresh(); line.refresh_from_db(); print('  received field', line.received, 'on hand', P('طلب').quantity, 'supplier owed +', sup_bal(sup)-s0)
print('== delivered: 6 simultaneous')
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'تسليم متزامن'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
c,m,t = new_part('تسليم', qty='10', cost='5')
boss.post(f'/orders/{o.pk}/items/add/', {'kind':'part','part':t.pk,'description':'تسليم','quantity':'2','unit_price':'9'})
approve(boss,o); boss.post(f'/orders/{o.pk}/status/', {'status':'in_progress'}); boss.post(f'/orders/{o.pk}/status/', {'status':'ready'})
print('  codes', parallel([mk(f'/orders/{o.pk}/status/', {'status':'delivered'}) for _ in range(6)])); print('  on hand', P('تسليم').quantity, '(expect 8)')
print('== deliver more than stock')
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'أكثر من المخزن'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
c,m,u = new_part('قليل', qty='1', cost='5')
c,h = boss.post(f'/orders/{o.pk}/items/add/', {'kind':'part','part':u.pk,'description':'قليل','quantity':'5','unit_price':'9'}); print('  add warn', msgs(h))
approve(boss,o); [boss.post(f'/orders/{o.pk}/status/', {'status':x_}) for x_ in ('in_progress','ready')]
c,h = boss.post(f'/orders/{o.pk}/status/', {'status':'delivered'}); print('  on hand', P('قليل').quantity, msgs(h))
print('books', books(ws))
