"""«Login as» a workshop, and deleting a whole workshop that has every kind of record, while another stays untouched."""
import io, zipfile, glob, os, subprocess
from django.apps import apps as dj
from qa import *
from apps.accounts.models import LoginFailure
from apps.core.models import ActivityLog
from apps.console.models import AdminLog, SubscriptionPayment
fresh(); LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); other = Workshop.objects.get(name='اشتراك-1')
root = Web().login('root','Strong-pass-77')
print('== login as')
c, h = root.post(f'/platform/workshops/{ws.pk}/login-as/', {'password':'wrong'}); print(' wrong password ->', msgs(h)[:1])
c, h = root.post(f'/platform/workshops/{ws.pk}/login-as/', {'password':'Strong-pass-77'}); print(' enter:', c, 'workshop page', ws.name in h, '| way-back bar', '/platform/return/' in h)
print(' console closed while inside:', root.req('/platform/', follow=False)[0])
fresh(); print(' recorded in workshop log:', ActivityLog.objects.filter(workshop=ws, action='platform_login').exists(), '| in platform log:', AdminLog.objects.filter(action='login_as', workshop=ws).exists())
root.req('/platform/return/', {}, follow=False); print(' back to console:', root.req('/platform/', follow=False)[0])
w = Web().login('boss','Strong-pass-77'); w.req('/platform/return/', {}, follow=False); print(' ordinary owner using the way back gets console:', w.req('/platform/', follow=False)[0])
print('== delete workshop')
def census(exclude=None):
    fresh(); out = {}
    for m in dj.get_models():
        if m._meta.app_label in ('contenttypes','sessions','admin') or m.__name__ in ('Permission','FormToken','LoginFailure','AdminLog'): continue
        out[m._meta.label] = m.objects.count()
    return out
def mine(w):
    fresh()
    return {'customers': Customer.objects.filter(workshop=w).count(), 'orders': WorkOrder.objects.filter(workshop=w).count(), 'invoices': Invoice.objects.filter(workshop=w).count(), 'payments': Payment.objects.filter(invoice__workshop=w).count(),
            'entries': Entry.objects.filter(workshop=w).count(), 'moves': StockMovement.objects.filter(part__workshop=w).count(), 'slips': Payslip.objects.filter(workshop=w).count(), 'users': User.objects.filter(workshop=w).count()}
o2 = Web(); o2.get('/register/'); o2.post('/register/', {'workshop_name':'ورشة تبقى','username':'keeper','password1':'Strong-pass-77','password2':'Strong-pass-77'}); fresh(); Workshop.objects.filter(name='ورشة تبقى').update(approved=True)
keep = Workshop.objects.get(name='ورشة تبقى'); k = Web().login('keeper','Strong-pass-77')
k.post('/customers/new/', {'name':'باق','phone':'1'}); fresh(); k.post(f'/customers/{Customer.objects.get(workshop=keep).pk}/vehicles/new/', {'plate':'KEEP','make':'a','model':'b'}); fresh()
k.post('/orders/new/', {'vehicle': Vehicle.objects.get(workshop=keep).pk, 'complaint':'x'}); k.post('/finance/vouchers/add/', {'kind':'income','amount':'50','date':'2026-11-30','cashbox':Cashbox.objects.filter(workshop=keep).first().pk if Cashbox.objects.filter(workshop=keep) else ''})
k.get('/finance/cashboxes/'); before_keep = mine(keep); mine_before = mine(ws); pays = SubscriptionPayment.objects.filter(workshop=ws).count(); total_pays = SubscriptionPayment.objects.count()
print(' deleting:', mine_before)
for label, data in (('wrong name', {'name':'x','password':'Strong-pass-77'}), ('wrong password', {'name':ws.name,'password':'no'})):
    c, h = root.post(f'/platform/workshops/{ws.pk}/delete/', data); fresh(); print(f'  {label}: still there {Workshop.objects.filter(pk=ws.pk).exists()}', msgs(h)[:1])
pk = ws.pk
c, h = root.post(f'/platform/workshops/{pk}/delete/', {'name':ws.name,'password':'Strong-pass-77'}); fresh(); print(' result', c, msgs(h)[:1]); print(' gone:', not Workshop.objects.filter(pk=pk).exists())
left = {m._meta.label: m.objects.filter(workshop_id=pk).count() for m in dj.get_models() if any(f.name=='workshop' for f in m._meta.fields)}
print(' rows still pointing at it:', {a:b for a,b in left.items() if b} or 'none')
print(' platform payment history kept:', SubscriptionPayment.objects.count() == total_pays, f'({pays} of this workshop)')
print(' other workshop unchanged:', mine(keep) == before_keep, mine(keep)); print(' its books:', books(keep))
print(' deleted owner can sign in:', Web().login('boss','Strong-pass-77').req('/', follow=False)[0] == 200)
z = sorted(glob.glob(f'/home/khattab/LocalServer/banan/projects/bananauto/backups/deleted-workshops/ws{pk}-*.zip'), key=os.path.getmtime)[-1]
names = zipfile.ZipFile(z).namelist(); print(' saved copy', os.path.basename(z), len(names), 'files:', names)
print(' console pages after deletion:', [root.req(u, follow=False)[0] for u in ('/platform/','/platform/workshops/','/platform/payments/','/platform/reports/','/platform/log/','/platform/tickets/')])
