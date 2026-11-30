import json, base64, io
from qa import *
from datetime import timedelta
from django.utils import timezone
from django.urls import reverse
from PIL import Image
from apps.console.models import SubscriptionPayment, PlatformSettings, Ticket
from apps.roadside.models import RoadsideRequest
from apps.customers.models import BookingRequest
from apps.workorders.models import Signature, InsuranceClaim
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
boss = Web().login('boss','Strong-pass-77'); anon = Web(); v = Vehicle.objects.get(workshop=ws, plate='12345', make='Toyota')
def last_order(): fresh(); return WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
print('== quick reception')
n = WorkOrder.objects.filter(workshop=ws).count(); c,h = boss.post('/orders/quick/', {'plate':'99887','complaint':'لا تشتغل','customer_name':'عميل سريع','customer_phone':'55333333','odometer':'120000','plate_style':'','make':'Kia','model':'Rio','year':'2020','zones':''}); fresh(); print('  new car ->', WorkOrder.objects.filter(workshop=ws).count()-n, msgs(h)[:1])
c,h = boss.post('/orders/quick/', {'plate':'12345','complaint':'لوحة مكررة'}); o = last_order(); print('  plate 12345 exists twice: opened for customer', o.customer.name)
c,h = boss.post('/orders/quick/', {'plate':'55555','complaint':'x','customer_name':'س','customer_phone':'55333333','odometer':'99999999999'}); print('  huge odometer http', c)
print('== roadside SOS')
anon.get(f'/v/{v.token}/sos/'); c,h = anon.post(f'/v/{v.token}/sos/', {'problem':'battery','lat':'25.3','lng':'51.5','phone':'55222222','note':'','accuracy':'10','address':''}); fresh(); r = RoadsideRequest.objects.filter(workshop=ws).order_by('-pk').first(); print('  request', c, bool(r))
if r:
    n = WorkOrder.objects.filter(workshop=ws).count(); boss.post(f'/roadside/{r.pk}/order/'); fresh(); r.refresh_from_db(); print('  order opened', WorkOrder.objects.filter(workshop=ws).count()-n, 'sos status', r.status)
print('== public booking')
anon.get('/w/qa-shop/'); d = (timezone.localdate()+timedelta(days=2)).isoformat(); c,h = anon.post('/w/qa-shop/', {'name':'زائر','phone':'55444444','plate':'12345','preferred_date':d,'note':'فحص'}); fresh(); b = BookingRequest.objects.filter(workshop=ws).order_by('-pk').first(); print('  booking', c, bool(b), b and b.vehicle.customer.name)
print('== signature and insurance claim')
buf = io.BytesIO(); Image.new('RGB',(200,80),'white').save(buf,'PNG'); png = 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()
o = last_order(); c,h = boss.post(f'/orders/{o.pk}/sign/in/', {'image':png,'signer_name':'العميل'}); fresh(); print('  signature saved', Signature.objects.filter(order=o).count(), msgs(h)[:1])
boss.post(f'/orders/{o.pk}/sign/in/', {'image':png,'signer_name':'شخص آخر'}); fresh(); print('  re-sign replaces previous signature ->', [s.signer_name for s in Signature.objects.filter(order=o)])
c,h = boss.get(f'/orders/{o.pk}/claim/new/'); fields = re.findall(r'<(?:input|select|textarea)[^>]*name="(\w+)"', h); data = {f:'' for f in fields if f!='csrfmiddlewaretoken'}; data.update({'insurer':'شركة التأمين','status':'draft'})
c,h = boss.post(f'/orders/{o.pk}/claim/new/', data); fresh(); cl = InsuranceClaim.objects.filter(workshop=ws).first(); print('  claim saved', bool(cl), c, msgs(h)[:2])
print('== platform console')
User.objects.filter(username='root').exists() or User.objects.create_superuser('root', password='Strong-pass-77')   # what createsuperuser does at install
root = Web().login('root','Strong-pass-77'); print('  console home', root.req('/platform/', follow=False)[0])
def end(): fresh(); ws.refresh_from_db(); return ws.subscription_ends
e0 = end(); pay = {'workshop':ws.pk,'amount':'300','months':'1','currency':'QAR','method':'bank','paid_on':'2026-11-30','reference':'','note':''}
root.get('/platform/payments/new/')
def mk():
    w = Web().login('root','Strong-pass-77'); w.get('/platform/payments/new/'); return lambda: w.post('/platform/payments/new/', pay)[0]
root.post('/platform/payments/new/', pay); print('  one payment: end', e0, '->', end())
for bad in ('0','-5','NaN'):
    n = SubscriptionPayment.objects.count(); c,h = root.post('/platform/payments/new/', dict(pay, amount=bad)); fresh(); print('  amount', bad, c, 'added', SubscriptionPayment.objects.count()-n)
n = SubscriptionPayment.objects.count(); print('  6 simultaneous', parallel([mk() for _ in range(6)])); fresh(); print('  payments added', SubscriptionPayment.objects.count()-n, 'numbers unique', len(set(SubscriptionPayment.objects.values_list('number',flat=True)))==SubscriptionPayment.objects.count(), 'end', end())
print('== expired subscription')
fresh(); ws.refresh_from_db(); keep = ws.subscription_ends
for label, days in (('grace',2),('locked',60)):
    ws.subscription_ends = timezone.localdate()-timedelta(days=days); ws.save()
    b2 = Web().login('boss','Strong-pass-77'); g = b2.req('/', follow=False)[0]; n = WorkOrder.objects.filter(workshop=ws).count(); b2.get('/orders/new/'); b2.post('/orders/new/', {'vehicle':v.pk,'complaint':'بعد الانتهاء'}); fresh()
    n2 = Expense.objects.filter(workshop=ws).count(); b2.post('/expenses/', {'category':'rent','amount':'1','date':'2026-11-30'}); fresh()
    fresh(); ap = anon.get(f'/v/{v.token}/')[0]
    print(f'  {label}: dashboard {g}, new order added {WorkOrder.objects.filter(workshop=ws).count()-n}, expense added {Expense.objects.filter(workshop=ws).count()-n2}, customer passport {ap}')
ws.subscription_ends = keep; ws.save()
t = Ticket.objects.filter(workshop=ws).first() or Ticket.objects.create(workshop=ws, subject='سؤال')
pages = [(n, reverse('platform:'+n)) for n in ('home','workshops','workshop_new','payments','payment_new','reports','ai','tickets','quotes','broadcasts','staff','settings','log','backups','plates','plate_new')]
pages += [('workshop', reverse('platform:workshop', args=[ws.pk])), ('ticket', reverse('platform:ticket', args=[t.pk])), ('receipt', reverse('platform:receipt', args=[SubscriptionPayment.objects.first().pk]))]
r = Web().login('root','Strong-pass-77')
json.dump({'pages':{'root':[('p_'+n,u) for n,u in pages]}, 'sessions':{'root': next(c.value for c in r.jar if c.name=='bananauto_session')}}, open('/tmp/ba_qa/crawl.json','w'))
