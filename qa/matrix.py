"""Every URL x GET/POST x role. Nothing may answer 500; outsiders and other workshops may not change a thing in workshop A."""
import json, hashlib, re
from qa import *
from django.apps import apps as dj
from django.urls import get_resolver, URLResolver
from apps.accounts.models import LoginFailure
from apps.console.models import Ticket, SubscriptionPayment
from apps.customers.models import BookingRequest
from apps.core.models import Notification, PublicService
from apps.roadside.models import RoadsideRequest, ValetRequest
from apps.workorders.models import *
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
urls=[]
def walk(r, prefix, ns):
    for p in r.url_patterns:
        if isinstance(p, URLResolver): walk(p, prefix+str(p.pattern), ns+([p.namespace] if p.namespace else []))
        else: urls.append(('/'+prefix+str(p.pattern), ':'.join(ns+[p.name or ''])))
walk(get_resolver(), '', [])
urls=[u for u in urls if not u[0].startswith(('/admin/','/^media','/logout','/i18n'))]
def first(m, **kw):
    o = m.objects.filter(**(kw or {'workshop': ws})).order_by('pk').first(); return o.pk if o else 999999
from apps.inventory.models import PurchaseOrder
o = WorkOrder.objects.filter(workshop=ws, invoice__isnull=False).first(); v = o.vehicle; inv = o.invoice
ids = {'customers': first(Customer), 'orders': o.pk, 'invoices': inv.pk, 'inventory': first(Part), 'supplier': first(Supplier), 'po': first(PurchaseOrder), 'mv': StockMovement.objects.filter(part__workshop=ws).first().pk,
       'emp': first(Employee), 'adv': first(Advance), 'inc': first(Incentive), 'slip': first(Payslip), 'box': first(Cashbox), 'voucher': first(Voucher), 'expense': first(Expense), 'pkg': first(ServicePackage), 'buy': first(PackagePurchase),
       'booking': first(BookingRequest), 'note': first(Notification), 'sos': first(RoadsideRequest), 'valet': first(ValetRequest), 'claim': first(InsuranceClaim), 'bay': first(Bay), 'ticket': first(Ticket), 'service': first(PublicService), 'account': User.objects.get(username='tech').pk, 'sub': first(SubscriptionPayment)}
def concrete(path, name):
    pk = ids['orders']
    key = {'notification':'note','expense_delete':'expense','customers:package_toggle':'pkg','customers:package_cancel':'buy','customers:booking_done':'booking','customers:reminder_send':'customers','customers:vehicle':None,
           'inventory:supplier':'supplier','inventory:po_':'po','inventory:movement_reverse':'mv','payroll:employee':'emp','payroll:technician':'emp','payroll:advance':'adv','payroll:incentive':'inc','payroll:payslip':'slip','payroll:account':'account',
           'finance:cashbox':'box','finance:customer':'customers','finance:supplier':'supplier','finance:employee':'emp','finance:voucher':'voucher','roadside:valet':'valet','roadside:':'sos','orders:claim':'claim','orders:bay':'bay',
           'my_receipt':'sub','support':'ticket','public_service':'service','platform:payment':'sub','platform:receipt':'sub','platform:ticket':'ticket','platform:':None,'sign':None,
           'customers:':'customers','orders:':'orders','invoices:':'invoices','inventory:':'inventory'}
    val = next((ids[k] if k else 1 for n,k in key.items() if name.startswith(n)), 1)
    if name.startswith('customers:vehicle') or name=='customers:sticker': val = v.pk
    if name == 'orders:claim_new': val = ids['orders']
    path = path.replace('<int:pk>', str(val)).replace('<int:customer_pk>', str(ids['customers'])).replace('<int:order_pk>', str(ids['orders']))
    path = path.replace('<int:item_pk>', str(o.items.first().pk)).replace('<int:payment_pk>', str(inv.payments.first().pk if inv.payments.first() else 1)).replace('<int:purchase_pk>', str(ids['buy'])).replace('<int:photo_pk>','1').replace('<int:diag_pk>','1')
    tok = {'verify_invoice': inv.token, 'track': o.token, 'claim_public': getattr(InsuranceClaim.objects.filter(workshop=ws).first(),'token','x')}.get(name, v.token)
    return path.replace('<str:token>', tok).replace('<str:req_token>', 'nope').replace('<slug:slug>', ws.slug or 'qa-shop').replace('<str:stage>','in').replace('<str:name>','nope').replace('<uidb64>','x').replace('<token>','y')
MODELS = [m for m in dj.get_models() if m._meta.app_label in ('accounts','billing','core','customers','finance','inventory','payroll','workorders','roadside','console') and m.__name__ not in ('FormToken','LoginFailure')]
def snapshot():
    fresh(); out={}
    for m in MODELS:
        names=[f.name for f in m._meta.fields]
        if 'workshop' in names: q=m.objects.filter(workshop=ws)
        elif m.__name__=='Workshop': q=m.objects.filter(pk=ws.pk)
        elif m.__name__ in ('WorkOrderItem','Signature','OrderPhoto','OrderNote','Diagnosis','Inspection'): q=m.objects.filter(order__workshop=ws)
        elif m.__name__=='Payment': q=m.objects.filter(invoice__workshop=ws)
        elif m.__name__=='StockMovement': q=m.objects.filter(part__workshop=ws)
        elif m.__name__=='PurchaseLine': q=m.objects.filter(po__workshop=ws)
        else: continue
        rows=[{k:str(v_) for k,v_ in r.items() if k not in ('last_login','updated_at')} for r in q.order_by('pk').values()]
        out[m.__name__]=(len(rows), hashlib.md5(json.dumps(rows).encode()).hexdigest())
    return out
PUBLIC = {'verify_invoice','passport','track','sos','sos_status','valet','valet_status','claim_public','workshop_page','login','register','password_reset','password_reset_done','password_reset_confirm','password_reset_complete','quote','manifest','sw','offline'}
w2 = Web(); w2.get('/register/'); w2.post('/register/', {'workshop_name':'ورشة ثالثة','username':'intruder','password1':'Strong-pass-77','password2':'Strong-pass-77'}); fresh()
Workshop.objects.filter(name='ورشة ثالثة').update(approved=True)
boss = Web().login('boss','Strong-pass-77'); boss.post('/staff/employees/new/', {'name':'مكتب3','pay_type':'monthly','rate':'3000','is_active':'on','access':'advisor','username':'desk3','password':'Strong-pass-77'})
roles = {'anon': Web(), 'intruder': Web().login('intruder','Strong-pass-77'), 'tech': Web().login('tech','Strong-pass-77'), 'advisor': Web().login('desk3','Strong-pass-77'), 'owner': boss}
errors=[]; changed={}; reach={r:{'GET':[], 'POST':[]} for r in roles}; table=[]
base_snap = snapshot()
for role, web in roles.items():
    for path, name in urls:
        u = concrete(path, name)
        for method in ('GET','POST'):
            if role=='owner' and method=='POST': continue
            code = web.req(u, None if method=='GET' else {}, follow=False)[0]
            table.append((role, method, name, u, code))
            if code >= 500: errors.append((role, method, u, code))
            if code == 200: reach[role][method].append(name)
            if method=='POST' and role!='owner':
                now = snapshot()
                diff=[k for k in now if now[k]!=base_snap.get(k)]
                if diff: changed.setdefault(role,[]).append((name, diff)); base_snap=now
print('urls', len(urls), 'requests', len(table)); print('500:', errors or 'none')
for r in ('anon','intruder','tech','advisor'):
    print(f'== {r}: POSTs that changed workshop A ->', changed.get(r) or 'none')
for r in ('anon','intruder'):
    print(f'== {r}: 200 outside public pages (GET):', [n for n in reach[r]['GET'] if n not in PUBLIC])
print('== tech GET 200:', [n for n in reach['tech']['GET'] if n not in PUBLIC])
print('== advisor GET 200:', [n for n in reach['advisor']['GET'] if n not in PUBLIC])
json.dump(table, open('/tmp/ba_qa/matrix.json','w'))
