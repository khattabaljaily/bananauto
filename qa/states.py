"""Every status -> every status, per role, with and without an invoice, through the real endpoint.
The expected table is written here from the owner's decisions, not imported from the code."""
from qa import *
from apps.accounts.models import LoginFailure
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh(); v = Vehicle.objects.filter(workshop=ws, plate='12345').first()
boss = Web().login('boss','Strong-pass-77')
from apps.accounts import perms as _perms
if not User.objects.filter(username='desk3').exists():
    boss.post('/staff/employees/new/', {'name':'مكتب3','pay_type':'monthly','rate':'3000','is_active':'on','access':'advisor','username':'desk3','password':'Strong-pass-77'})
fresh(); _d = User.objects.get(username='desk3'); boss.post('/users/permissions/', {'u': _d.pk, 'perm': list(_perms.OFFICE_DEFAULT)})
fresh(); _d.refresh_from_db(); assert set(_d.workshop_perms) == set(_perms.OFFICE_DEFAULT), 'desk3 perms'
desk = Web().login('desk3','Strong-pass-77'); tech = Web().login('tech','Strong-pass-77'); tid = User.objects.get(username='tech').pk
ALL = ('received','quoted','approved','in_progress','ready','delivered','cancelled')
OPEN = {'received':'quoted approved cancelled','quoted':'received approved cancelled','approved':'received quoted in_progress ready delivered cancelled',
        'in_progress':'received quoted approved ready delivered cancelled','ready':'received quoted in_progress delivered cancelled','delivered':'cancelled','cancelled':'received'}
def expected(frm, role, invoiced):
    if role == 'tech_other': return set()
    if role == 'tech': return {{'approved':'in_progress','in_progress':'ready'}.get(frm)} - {None}
    s = set(OPEN[frm].split())
    if invoiced or frm == 'delivered':
        s -= {'received','quoted'}
        if role != 'owner': s -= {'cancelled'}
    return s
PATH = {'received':[], 'quoted':['quoted'], 'approved':['approved'], 'in_progress':['approved','in_progress'], 'ready':['approved','ready'], 'delivered':['approved','delivered'], 'cancelled':['cancelled']}
def make(frm, role, invoiced):
    d = {'vehicle': v.pk, 'complaint': f'state {frm} {role} {invoiced}'}
    if role == 'tech': d['technician'] = tid
    boss.post('/orders/new/', d); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
    if role == 'tech': boss.post(f'/orders/{o.pk}/technician/', {'technician': tid})
    boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':'s','quantity':'1','unit_price':'10','part':''})
    for s in PATH[frm]: boss.post(f'/orders/{o.pk}/status/', {'status': s})
    if invoiced: boss.post(f'/invoices/from-order/{o.pk}/')
    fresh(); o.refresh_from_db(); assert o.status == frm, (frm, o.status); return o
bad = []; n = 0
for role, web in (('owner',boss),('advisor',desk),('tech',tech),('tech_other',tech)):
    for invoiced in (False, True):
        for frm in (('approved','in_progress','ready','delivered') if invoiced else ALL):
            for to in ALL:
                if to == frm: continue
                o = make(frm, role, invoiced)
                web.post(f'/orders/{o.pk}/status/', {'status': to, 'reason': 'تجربة الجدول'}); fresh(); o.refresh_from_db(); n += 1
                want = to in expected(frm, role, invoiced); got = o.status == to
                if want != got or (not got and o.status != frm): bad.append((role, 'invoiced' if invoiced else '', frm, to, 'expected', want, 'now', o.status))
print(n, 'transitions tried;', len(bad), 'differ'); [print(' ', b) for b in bad[:40]]
print('books', books(ws))
