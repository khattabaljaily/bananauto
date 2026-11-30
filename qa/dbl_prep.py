import json
from qa import *
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh(); v = Vehicle.objects.get(workshop=ws, plate='12345', make='Toyota')
boss = Web().login('boss','Strong-pass-77')
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint':'ضغطتان'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':'خ','quantity':'1','unit_price':'1000','part':''}); approve(boss,o); boss.post(f'/invoices/from-order/{o.pk}/'); fresh(); inv = Invoice.objects.get(order=o)
part = Part.objects.get(workshop=ws, name='فلتر زيت'); box = Cashbox.objects.filter(workshop=ws, kind='cash', is_active=True).first()
w = Web().login('boss','Strong-pass-77'); json.dump({'session': next(c.value for c in w.jar if c.name=='bananauto_session'), 'inv': inv.pk, 'part': part.pk, 'box': box.pk, 'order': o.pk}, open('/tmp/ba_qa/dbl.json','w'))
json.dump({'inv':inv.pk,'part_moves':part.movements.count(),'exp':Expense.objects.filter(workshop=ws).count(),'adv':Advance.objects.filter(workshop=ws).count(),'items':o.items.count(),'order':o.pk,'part':part.pk}, open('/tmp/ba_qa/dbl_before.json','w'))
