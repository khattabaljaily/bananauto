import json
from qa import *
from apps.accounts.models import LoginFailure
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh(); v = Vehicle.objects.get(workshop=ws, plate='12345', make='Toyota')
boss = Web().login('boss','Strong-pass-77'); tech = User.objects.get(username='tech')
def order(complaint, **kw):
    boss.post('/orders/new/', dict({'vehicle': v.pk, 'complaint': complaint}, **kw)); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
    boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':'خدمة','quantity':'1','unit_price':'300','part':''}); return o
a = order('تجربة الأزرار'); b = order('تجربة الرفض'); approve  ; boss.post(f'/orders/{b.pk}/status/', {'status':'quoted'})
c = order('تجربة الفني', technician=tech.pk); approve(boss, c)
boss.post('/finance/vouchers/add/', {'kind':'income','amount':'1000','date':'2026-11-30','cashbox':Cashbox.objects.filter(workshop=ws,kind='cash').first().pk}) if Cashbox.objects.filter(workshop=ws).exists() else None
d = order('تجربة رد المبلغ'); approve(boss, d); boss.post(f'/invoices/from-order/{d.pk}/'); fresh(); inv = Invoice.objects.get(order=d); boss.post(f'/invoices/{inv.pk}/pay/', {'amount':'100','method':'cash'})
boss.post('/customers/new/', {'name':'للحذف','phone':'55000999','notes':''}); fresh(); free = Customer.objects.get(workshop=ws, name='للحذف')
for o in (b,): o.refresh_from_db()
sessions = {}
for u in ('boss','tech'):
    w = Web().login(u,'Strong-pass-77'); sessions[u] = next(x.value for x in w.jar if x.name == 'bananauto_session')
json.dump({'sessions': sessions, 'a': a.pk, 'b': b.pk, 'b_token': b.token, 'c': c.pk, 'd': d.pk, 'inv': inv.pk, 'free': free.pk, 'used': v.customer_id}, open('/tmp/ba_qa/ui.json','w'))
