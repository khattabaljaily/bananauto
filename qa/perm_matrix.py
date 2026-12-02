"""Khattab Test 3.4 — live matrix of the per-user permissions (commit aff7518).
For every workshop route: without its key -> 403 on GET and POST and no change in the database; with only its key ->
reachable, and the page offers no link/form to a route the user would be refused. Owner-only / tech-only routes refused
to an employee holding every key. Then another workshop's owner against every route with workshop A's ids."""
import hashlib, json, re, sys
from urllib.parse import urlparse
from qa import *
from django.urls import get_resolver, URLResolver, resolve, Resolver404
from django.apps import apps as dj
from apps.accounts import perms
from apps.accounts.models import LoginFailure
from apps.console.models import Ticket, SubscriptionPayment
from apps.customers.models import BookingRequest
from apps.core.models import Notification, PublicService
from apps.roadside.models import RoadsideRequest, ValetRequest
from apps.workorders.models import *
from apps.inventory.models import PurchaseOrder
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()

urls = {}
def walk(r, prefix, ns):
    for p in r.url_patterns:
        if isinstance(p, URLResolver): walk(p, prefix + str(p.pattern), ns + ([p.namespace] if p.namespace else []))
        else: urls[':'.join(ns + [p.name or ''])] = '/' + prefix + str(p.pattern)
walk(get_resolver(), '', [])

def first(m, **kw):
    o = m.objects.filter(**(kw or {'workshop': ws})).order_by('pk').first(); return o.pk if o else 999999
o = WorkOrder.objects.filter(workshop=ws, invoice__isnull=False, items__isnull=False).order_by('-pk').first(); v = o.vehicle; inv = o.invoice
ids = {'customers': o.customer_id, 'orders': o.pk, 'invoices': inv.pk, 'inventory': first(Part), 'supplier': first(Supplier),
       'po': first(PurchaseOrder), 'mv': StockMovement.objects.filter(part__workshop=ws).order_by('pk').first().pk,
       'emp': first(Employee), 'adv': first(Advance), 'inc': first(Incentive), 'slip': first(Payslip), 'box': first(Cashbox),
       'voucher': first(Voucher), 'expense': first(Expense), 'pkg': first(ServicePackage), 'buy': first(PackagePurchase),
       'booking': first(BookingRequest), 'note': first(Notification), 'sos': first(RoadsideRequest), 'valet': first(ValetRequest),
       'claim': first(InsuranceClaim), 'bay': first(Bay), 'ticket': first(Ticket), 'service': first(PublicService),
       'account': User.objects.get(username='tech').pk, 'sub': first(SubscriptionPayment)}
KEYMAP = [('notification', 'note'), ('expense_delete', 'expense'), ('customers:package_toggle', 'pkg'), ('customers:package_cancel', 'buy'),
          ('customers:booking_done', 'booking'), ('customers:reminder_send', 'customers'), ('inventory:supplier', 'supplier'),
          ('inventory:po_', 'po'), ('inventory:movement_reverse', 'mv'), ('payroll:employee', 'emp'), ('payroll:technician', 'emp'),
          ('payroll:advance', 'adv'), ('payroll:incentive', 'inc'), ('payroll:payslip', 'slip'), ('payroll:account', 'account'),
          ('finance:cashbox', 'box'), ('finance:customer', 'customers'), ('finance:supplier', 'supplier'), ('finance:employee', 'emp'),
          ('finance:voucher', 'voucher'), ('roadside:valet', 'valet'), ('roadside:', 'sos'), ('orders:claim', 'claim'), ('orders:bay', 'bay'),
          ('my_receipt', 'sub'), ('support', 'ticket'), ('public_service', 'service'), ('alert_open', 'note'),
          ('customers:', 'customers'), ('orders:', 'orders'), ('invoices:', 'invoices'), ('inventory:', 'inventory')]
def concrete(name):
    path = urls[name]
    val = next((ids[k] for n, k in KEYMAP if name.startswith(n)), 1)
    if name.startswith('customers:vehicle') or name == 'customers:sticker': val = v.pk
    if name in ('orders:claim_new',): val = ids['orders']
    item = o.items.order_by('pk').first(); pay = inv.payments.order_by('pk').first()
    path = (path.replace('<int:pk>', str(val)).replace('<int:customer_pk>', str(ids['customers'])).replace('<int:order_pk>', str(ids['orders']))
            .replace('<int:item_pk>', str(item.pk)).replace('<int:payment_pk>', str(pay.pk if pay else 1)).replace('<int:purchase_pk>', str(ids['buy']))
            .replace('<int:photo_pk>', '1').replace('<int:diag_pk>', '1').replace('<int:user_pk>', str(ids['account'])))
    return re.sub(r'<[^>]+>', 'x', path.replace('<str:stage>', 'in'))

MODELS = [m for m in dj.get_models() if m._meta.app_label in ('accounts', 'billing', 'core', 'customers', 'finance', 'inventory',
          'payroll', 'workorders', 'roadside', 'console') and m.__name__ not in ('FormToken', 'LoginFailure', 'ActivityLog', 'Alert')]
def snapshot():
    fresh(); out = {}
    for m in MODELS:
        names = [f.name for f in m._meta.fields]
        if 'workshop' in names: q = m.objects.filter(workshop=ws)
        elif m.__name__ == 'Workshop': q = m.objects.filter(pk=ws.pk)
        elif 'order' in names: q = m.objects.filter(order__workshop=ws)
        else: continue
        rows = [{k: str(x) for k, x in r.items() if k not in ('last_login', 'updated_at', 'workshop_perms')} for r in q.order_by('pk').values()]
        out[m.__name__] = hashlib.md5(json.dumps(rows).encode()).hexdigest()
    return out

boss = Web().login('boss', 'Strong-pass-77')
if not User.objects.filter(username='pm').exists():
    boss.post('/staff/employees/new/', {'name': 'مصفوفة', 'pay_type': 'monthly', 'rate': '1', 'is_active': 'on', 'access': 'advisor',
                                         'username': 'pm', 'password': 'Strong-pass-77'})
fresh(); pm = User.objects.get(username='pm'); assert pm.workshop_id == ws.pk and pm.role == 'advisor'
def set_perms(keys):
    User.objects.filter(pk=pm.pk).update(workshop_perms=sorted(keys)); fresh()
web = Web().login('pm', 'Strong-pass-77')

def offered(html, here):
    """route names of internal links and form actions on the page"""
    out = set()
    for href in re.findall(r'(?:href|action|formaction|data-href|data-url)="([^"#]+)"', html):
        p = urlparse(href)
        if p.netloc and p.netloc != '127.0.0.1:8765': continue
        path = p.path or here
        if path.startswith(('/static/', '/media/', '/sig/', 'tel:', 'mailto:')) or not path.startswith('/'): continue
        try: out.add(resolve(path).view_name)
        except Resolver404: out.add('UNRESOLVED ' + path)
    return out

ws_routes = [r for r in perms.ROUTES if r in urls]
fails, leaks, errors, checked = [], [], [], 0
for r in ws_routes:
    need = perms.ROUTES[r]; u = concrete(r)
    if need == perms.OPEN: continue
    if need in (perms.OWNER_ONLY, perms.TECH_ONLY):
        set_perms(perms.ALL_KEYS)
        for m in ('GET', 'POST'):
            c = web.req(u, None if m == 'GET' else {}, follow=False)[0]; checked += 1
            if c != 403: fails.append((r, m, 'employee with every key', c))
        continue
    opening = {need} if isinstance(need, str) else set(need)
    deny = set(perms.ALL_KEYS) - opening
    set_perms(deny); before = snapshot()
    for m in ('GET', 'POST'):
        c = web.req(u, None if m == 'GET' else {}, follow=False)[0]; checked += 1
        if c != 403: fails.append((r, m, 'all keys but ' + '/'.join(sorted(opening)), c))
    after = snapshot()
    if after != before: fails.append((r, 'POST', 'DB CHANGED without key', [k for k in after if after[k] != before[k]]))
    if r in perms.ALSO:   # needs a second key too
        set_perms(set(perms.ALL_KEYS) - {perms.ALSO[r]})
        c = web.req(u, None, follow=False)[0]; checked += 1
        if c != 403: fails.append((r, 'GET', 'without ALSO ' + perms.ALSO[r], c))
    for k in sorted(opening):
        grant = {k} | ({perms.ALSO[r]} if r in perms.ALSO else set())
        set_perms(grant)
        c, h = web.req(u, None, follow=False); checked += 1
        if c in (403,) or c >= 500: fails.append((r, 'GET', 'only ' + k, c))
        if c >= 500: errors.append((r, k, c))
        if c == 200:
            for target in offered(h, u):
                if target.startswith('UNRESOLVED'): continue
                if target in perms.ROUTES and not perms.may_open(User.objects.get(pk=pm.pk), target):
                    leaks.append((r, 'only ' + k, 'offers', target))
print(f'routes {len(ws_routes)} · requests {checked}')
print('FAILS', len(fails)); [print('  ', f) for f in fails]
print('PAGES OFFERING REFUSED ROUTES', len(set(leaks))); [print('  ', l) for l in sorted(set(leaks))]
print('500s', errors or 'none')

# another workshop's owner, every route, workshop A's ids
w2n = 'ورشة دخيلة'
if not Workshop.objects.filter(name=w2n).exists():
    x = Web(); x.get('/register/'); x.post('/register/', {'workshop_name': w2n, 'username': 'intruder2', 'phone': '55000009',
                                                          'password1': 'Strong-pass-77', 'password2': 'Strong-pass-77'})
    fresh(); Workshop.objects.filter(name=w2n).update(approved=True)
intr = Web().login('intruder2', 'Strong-pass-77'); before = snapshot(); seen = []
for r in ws_routes:
    u = concrete(r)
    if u.count('/') <= 2 and not re.search(r'/\d+/', u): continue          # no id of A in the address
    for m in ('GET', 'POST'):
        c, h = intr.req(u, None if m == 'GET' else {}, follow=False)
        if c == 200 and m == 'GET': seen.append((r, u))
        if c >= 500: errors.append(('intruder', r, c))
after = snapshot()
print('INTRUDER GET 200 on A ids:', seen or 'none')
print('INTRUDER changed A:', [k for k in after if after[k] != before[k]] or 'none')
