from qa import *
ws = Workshop.objects.get(name='ورشة المراجعة'); cu = Customer.objects.get(workshop=ws); v = Vehicle.objects.get(workshop=ws)
boss = Web().login('boss','Strong-pass-77'); desk = Web().login('desk','Strong-pass-77'); tech = Web().login('tech','Strong-pass-77')
def part(n): fresh(); return Part.objects.get(workshop=ws, name=n)
def new_order(w=boss, complaint='تجربة'):
    w.post('/orders/new/', {'vehicle': v.pk, 'complaint': complaint}); fresh(); return WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
def add(w, o, desc, qty, price, p=None, kind='labor'):
    c,h = w.post(f'/orders/{o.pk}/items/add/', {'kind':kind,'part':p.pk if p else '','description':desc,'quantity':qty,'unit_price':price}); return c, msgs(h)
def status(w, o, s):
    c,h = w.post(f'/orders/{o.pk}/status/', {'status': s}); fresh(); o.refresh_from_db(); return c
def show(tag, o):
    fresh(); o.refresh_from_db(); inv = Invoice.objects.filter(order=o).first()
    print(f'  [{tag}] status={o.status} deducted={o.stock_deducted} total={o.total} filter={part("فلتر زيت").quantity}' + (f' inv.total={inv.total} paid={inv.paid} bal={inv.balance}' if inv else ''), 'cash=', {k:str(x) for k,x in cash(ws).items()})

print('== A: normal cycle')
o = new_order(); f = part('فلتر زيت')
add(boss,o,'فلتر زيت','2','35',f,'part'); add(boss,o,'أجرة','1','100')
for s in ('quoted','approved','in_progress','ready','delivered'): status(boss,o,s)
show('delivered',o)
c,h = boss.post(f'/invoices/from-order/{o.pk}/'); fresh(); inv = Invoice.objects.get(order=o)
c,h = boss.post(f'/invoices/{inv.pk}/pay/', {'amount':'170','method':'cash'}); show('paid in full',o)
print('  books', books(ws))

print('== B: TECHNICIAN pushes status / edits money')
o2 = new_order(complaint='فني'); add(boss,o2,'أجرة','1','500')
print('  tech add priced line:', add(tech,o2,'بند من الفني','1','999')[0], 'items', o2.items.count())
it = o2.items.first(); c,_ = tech.post(f'/orders/{o2.pk}/items/{it.pk}/delete/'); fresh(); print('  tech delete line ->', c, 'items now', o2.items.count())
print('  tech -> approved', status(tech,o2,'approved'), o2.status)
print('  tech -> delivered', status(tech,o2,'delivered'), o2.status)
print('  tech -> cancel PAID invoiced order', status(tech,o,'cancelled'), o.status); show('after tech cancel',o); print('  books', books(ws))
status(boss,o,'delivered'); show('boss re-deliver',o)

print('== C: delivered order moved BACK, then lines changed')
before = part('فلتر زيت').quantity
print('  move delivered -> received:', status(boss,o,'received'), o.status)
line = o.items.filter(part__isnull=False).first()
boss.post(f'/orders/{o.pk}/items/{line.pk}/delete/'); show('part line deleted',o)
print('  filter before', before, 'after delete', part('فلتر زيت').quantity, '(part left invoice; should return to shelf)')
add(boss,o,'فلتر زيت','5','35',part('فلتر زيت'),'part'); status(boss,o,'delivered'); show('added 5, delivered again',o)
print('  books', books(ws))
