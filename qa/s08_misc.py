from qa import *
from datetime import timedelta
from django.utils import timezone
from apps.roadside.models import ValetRequest
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh(); v = Vehicle.objects.get(workshop=ws); cu = v.customer
boss = Web().login('boss','Strong-pass-77'); anon = Web()
print('== valet fee')
boss.post('/settings/public-page/', {'public_enabled':'on','slug':'qa-shop','valet_enabled':'on','valet_fee':'50','public_about':'','public_hours':'','public_maps_url':''}); fresh(); ws.refresh_from_db(); print('  valet', getattr(ws,'valet_enabled',None), ws.valet_fee)
def ask(kind):
    anon.get(f'/v/{v.token}/valet/'); when = (timezone.localtime()+timedelta(days=1)).strftime('%Y-%m-%dT10:00')
    c,h = anon.post(f'/v/{v.token}/valet/', {'kind':kind,'address':'الدوحة','preferred_at':when,'phone':'55222222','note':'','lat':'','lng':''}); fresh(); return c, ValetRequest.objects.filter(workshop=ws).order_by('-pk').first()
c,r = ask('pickup'); print('  request', c, r and (r.kind, str(r.fee), r.status))
def mk(path, data):
    w = Web().login('boss','Strong-pass-77'); w.get('/'); return lambda: w.post(path, data)[0]
n0 = WorkOrder.objects.filter(workshop=ws).count()
print('  6 simultaneous "open order + fee"', parallel([mk(f'/roadside/valet/{r.pk}/order/', {}) for _ in range(6)])); fresh(); r.refresh_from_db()
new = WorkOrder.objects.filter(workshop=ws).count()-n0; print('  orders created', new, 'fee lines', WorkOrderItem.objects.filter(order__workshop=ws, unit_price=50).count())
print('== customer spam on public forms')
n0 = ValetRequest.objects.filter(workshop=ws).count(); [ask('pickup') for _ in range(12)]; fresh(); print('  12 valet submits -> new', ValetRequest.objects.filter(workshop=ws).count()-n0)
print('== delete a technician who has an open order')
boss.post('/staff/technicians/new/', {'name':'فني مؤقت','pay_type':'monthly','rate':'1000','is_active':'on','username':'temp','password':'Strong-pass-77'}); fresh(); t = User.objects.get(username='temp')
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint':'أمر الفني المؤقت','technician':t.pk}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
e = Employee.objects.get(user=t); c,h = boss.post(f'/staff/employees/{e.pk}/delete/'); fresh(); o.refresh_from_db()
print('  deleted:', msgs(h)[:1], '| order still assigned to deleted account:', o.technician_id == t.pk)
tw = Web().login('tech','Strong-pass-77'); c,h = tw.get('/orders/mine/'); print('  visible to another technician as unassigned:', 'أمر الفني المؤقت' in h)
c,h = boss.get(f'/orders/{o.pk}/'); sel = re.search(r'<select name="technician".*?</select>', h, re.S).group(0); print('  assign dropdown shows a selected technician:', ' selected' in sel)
print('== duplicates')
for i in range(2): boss.post('/customers/new/', {'name':'مكرر','phone':'55999999','notes':''})
fresh(); print('  same-phone customers', Customer.objects.filter(workshop=ws, phone='55999999').count())
c2 = Customer.objects.filter(workshop=ws, phone='55999999')[0]; boss.post(f'/customers/{c2.pk}/vehicles/new/', {'plate':'12345','make':'x','model':'y'}); fresh(); print('  vehicles with plate 12345:', Vehicle.objects.filter(workshop=ws, plate='12345').count())
print('== uploads')
import urllib.request, uuid
def upload(path, fields, name, data, ctype):
    tok = next(c.value for c in boss.jar if c.name=='csrftoken'); b = uuid.uuid4().hex; body = b''
    for k,val in dict(fields, csrfmiddlewaretoken=tok).items(): body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{val}\r\n'.encode()
    body += f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()+data+f'\r\n--{b}--\r\n'.encode()
    try: rr = boss.op.open(urllib.request.Request(BASE+path, body, {'Content-Type':f'multipart/form-data; boundary={b}','Referer':BASE+'/'}))
    except urllib.error.HTTPError as er: rr = er
    return rr.getcode()
from apps.workorders.models import OrderPhoto
for name,data,ct in (('x.html',b'<script>alert(1)</script>','text/html'),('x.png',b'not an image','image/png'),('big.png',b'0'*8_000_000,'image/png')):
    n = OrderPhoto.objects.filter(order=o).count(); code = upload(f'/orders/{o.pk}/photos/add/', {'stage':'other'}, name, data, ct); fresh(); print('  ', name, code, 'saved', OrderPhoto.objects.filter(order=o).count()-n)
print('== script injection in text fields')
boss.post('/customers/new/', {'name':'<img src=x onerror=alert(1)>','phone':'1','notes':''}); c,h = boss.get('/customers/'); print('  escaped in list:', '<img src=x' not in h)
print('books', [x for x in books(ws)[0] if not x.startswith('stock') and 'invoice #4' not in x])
