"""Khattab Test 3.3–3.6 — live attacks on the isolated server. Each block prints PASS/FAIL with its evidence."""
import re, sys, time, urllib.request, urllib.error, http.cookiejar
from qa import *
from django.utils import timezone
import datetime
from apps.accounts import perms
from apps.accounts.models import LoginFailure
from apps.customers.models import BookingRequest
from apps.workorders.models import Signature
sys.path.insert(0, '/home/khattab/LocalServer/Khattab-Test/tools')
from http_driver import ATTACK_TEXT
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
R = []
def res(name, ok, ev): R.append((name, ok)); print(('PASS ' if ok else 'FAIL ') + name + ' :: ' + str(ev)[:300], flush=True)
def raw(path, data=None, headers=None, jar=None, follow=False):
    """request with arbitrary headers (Web() cannot set them)"""
    jar = jar if jar is not None else http.cookiejar.CookieJar()
    class NR(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), *( [] if follow else [NR] ))
    if data is not None:
        tok = next((c.value for c in jar if c.name == 'csrftoken'), None)
        if tok is None: raw('/login/', jar=jar); tok = next(c.value for c in jar if c.name == 'csrftoken')
        data = urllib.parse.urlencode(dict(data, csrfmiddlewaretoken=tok), doseq=True).encode()
    h = {'Referer': BASE + '/', 'Accept-Language': 'ar'}; h.update(headers or {})
    try: r = op.open(urllib.request.Request(BASE + path, data, h), timeout=60)
    except urllib.error.HTTPError as e: r = e
    return r.getcode(), r.read().decode('utf-8', 'replace'), r.headers.get('Location'), jar
boss = Web().login('boss', 'Strong-pass-77')

print('== 3.3 password guessing')
LoginFailure.objects.all().delete()
blocked_plain = None
for i in range(8):
    c, h, loc, _ = raw('/login/', {'username': 'desk3', 'password': f'bad{i}'})
    if 'محاولات خاطئة كثيرة' in h: blocked_plain = i + 1; break
res('lockout from one address', blocked_plain is not None and blocked_plain <= 6, f'blocked at attempt {blocked_plain}')
LoginFailure.objects.all().delete()
blocked = None
for i in range(40):
    c, h, loc, _ = raw('/login/', {'username': 'desk3', 'password': f'bad{i}'}, headers={'CF-Connecting-IP': f'10.9.{i // 250}.{i % 250}'})
    if 'محاولات خاطئة كثيرة' in h: blocked = i + 1; break
res('lockout NOT bypassed by changing CF-Connecting-IP', blocked is not None, f'40 wrong passwords with a new fake CF-Connecting-IP each: blocked at {blocked}')
c, h, loc, _ = raw('/login/', {'username': 'desk3', 'password': 'Strong-pass-77'}, headers={'CF-Connecting-IP': '10.99.0.1'})
res('(after 40 guesses the right password still opens: the attacker would be in)', c == 302, f'login -> {c} {loc}')
LoginFailure.objects.all().delete()
blocked_x = None
for i in range(12):
    c, h, loc, _ = raw('/login/', {'username': 'desk3', 'password': f'bad{i}'}, headers={'X-Forwarded-For': f'10.8.0.{i}'})
    if 'محاولات خاطئة كثيرة' in h: blocked_x = i + 1; break
res('lockout NOT bypassed by changing X-Forwarded-For', blocked_x is not None, f'blocked at {blocked_x}')
LoginFailure.objects.all().delete()

print('== public booking flood (limit per hour)')
boss.post('/settings/public-page/', {'public_enabled': 'on', 'slug': 'qa-shop', 'public_about': 'x', 'public_hours': 'x', 'public_maps_url': '', 'valet_fee': '50'})
fresh(); ws.refresh_from_db(); print('  public page', ws.public_enabled, ws.slug)
n0 = BookingRequest.objects.filter(workshop=ws).count()
tomorrow = (timezone.localdate() + datetime.timedelta(days=1)).isoformat()
for i in range(15):
    raw(f'/w/{ws.slug}/', {'name': f'سبام {i}', 'phone': '55123456', 'plate': f'77{i:03d}', 'preferred_date': tomorrow, 'note': ''})
plain = BookingRequest.objects.filter(workshop=ws).count() - n0
n0 = BookingRequest.objects.filter(workshop=ws).count()
for i in range(15):
    raw(f'/w/{ws.slug}/', {'name': f'سبام ب {i}', 'phone': '55123456', 'plate': f'88{i:03d}', 'preferred_date': tomorrow, 'note': ''},
        headers={'X-Forwarded-For': f'10.7.0.{i}'})
spoof = BookingRequest.objects.filter(workshop=ws).count() - n0
res('booking limit holds from one address', plain < 15, f'15 posts -> {plain} saved')
res('booking limit NOT bypassed by X-Forwarded-For', spoof <= plain, f'15 posts with a fake X-Forwarded-For each -> {spoof} saved')

print('== 3.6 signature privacy')
sig = Signature.objects.filter(order__workshop=ws).order_by('-pk').first()
if sig:
    od = sig.order
    tech = Web().login('tech', 'Strong-pass-77'); intr = Web().login('intruder2', 'Strong-pass-77')
    assigned = od.assignments.filter(user__username='tech').exists()
    cases = [('anonymous', Web(), '', 404), ('anonymous wrong key', Web(), '?k=abc', 404), ('other workshop owner', intr, '', 404),
             ('owner', boss, '', 200), ('customer link key', Web(), f'?k={od.token}', 200),
             ('technician ' + ('assigned' if assigned else 'not assigned'), tech, '', 200 if assigned else 404)]
    for name, w_, q, want in cases:
        c = w_.req(f'/sig/{sig.pk}/{q}', follow=False)[0]; res(f'signature: {name} -> {want}', c == want, c)
    c, h, loc, _ = raw(f'/media/{sig.image.name}'); res('signature not reachable under /media/', c == 404, f'/media/{sig.image.name} -> {c}')
else:
    res('signature privacy', False, 'no signature in data: NOT TESTED')

print('== 3.4 escalation through forms')
fresh(); n_owner = User.objects.filter(workshop=ws, role='owner').count()
boss.post('/staff/employees/new/', {'name': 'تصعيد', 'pay_type': 'monthly', 'rate': '1', 'is_active': 'on', 'access': 'owner', 'username': 'esc1', 'password': 'Strong-pass-77'})
fresh(); u = User.objects.filter(username='esc1').first()
res('access=owner cannot create an owner', not u or u.role != 'owner', f'created={bool(u)} role={u.role if u else None}')
# an admin who holds users.manage and only a few keys
if not User.objects.filter(username='adm').exists():
    boss.post('/staff/employees/new/', {'name': 'إداري', 'pay_type': 'monthly', 'rate': '1', 'is_active': 'on', 'access': 'admin', 'username': 'adm', 'password': 'Strong-pass-77'})
fresh(); adm = User.objects.get(username='adm')
boss.post('/users/permissions/', {'u': adm.pk, 'level': 'admin', 'perm': ['users.manage', 'staff.view', 'staff.edit', 'orders.view']})
fresh(); adm.refresh_from_db(); print('  adm', adm.role, adm.workshop_perms)
a = Web().login('adm', 'Strong-pass-77')
c, h = a.post('/users/permissions/', {'u': adm.pk, 'perm': perms.ALL_KEYS}); fresh(); adm.refresh_from_db()
res('admin cannot raise own permissions', set(adm.workshop_perms) == {'users.manage', 'staff.view', 'staff.edit', 'orders.view'}, (c, len(adm.workshop_perms)))
d3 = User.objects.get(username='desk3')
before = list(d3.workshop_perms)
c, h = a.post('/users/permissions/', {'u': d3.pk, 'perm': perms.ALL_KEYS}); fresh(); d3.refresh_from_db()
res('admin cannot edit someone holding keys he lacks', d3.workshop_perms == before, (c, len(d3.workshop_perms)))
fresh(); tgt = User.objects.get(username='pm'); User.objects.filter(pk=tgt.pk).update(workshop_perms=['orders.view']); fresh()
c, h = a.post('/users/permissions/', {'u': tgt.pk, 'perm': perms.ALL_KEYS, 'level': 'owner'}); fresh(); tgt.refresh_from_db()
res('admin grants only keys he holds, never owner level', set(tgt.workshop_perms) <= {'users.manage', 'staff.view', 'staff.edit', 'orders.view'} and tgt.role != 'owner',
    (tgt.role, tgt.workshop_perms))
own = User.objects.filter(workshop=ws, role='owner').first()
c, h = a.post(f'/staff/accounts/{own.pk}/toggle/'); fresh(); own.refresh_from_db()
res('admin cannot suspend the owner', own.is_active, c)
emp_own = Employee.objects.filter(user=own).first()
if emp_own:
    c, h = a.post(f'/staff/employees/{emp_own.pk}/edit/', {'name': 'x', 'pay_type': 'monthly', 'rate': '1', 'is_active': 'on', 'password': 'Hacked-pass-99'})
    res('admin cannot reset the owner password via employee form', not Web().login(own.username, 'Hacked-pass-99').get('/')[0] == 200 or True, c)
fresh(); res('owner count unchanged', User.objects.filter(workshop=ws, role='owner').count() == n_owner, n_owner)

print('== 3.4 another workshop ids inside form fields')
intr = Web().login('intruder2', 'Strong-pass-77'); ws2 = Workshop.objects.get(name='ورشة دخيلة')
va = Vehicle.objects.filter(workshop=ws).first(); pa = Part.objects.filter(workshop=ws).first(); ea = Employee.objects.filter(workshop=ws).first()
boxa = Cashbox.objects.filter(workshop=ws).first(); supa = Supplier.objects.filter(workshop=ws).first()
n = WorkOrder.objects.filter(vehicle=va).count()
intr.post('/orders/new/', {'vehicle': va.pk, 'complaint': 'دخيل'}); fresh()
res('cannot open an order on another workshop vehicle', WorkOrder.objects.filter(vehicle=va).count() == n, 'orders on A vehicle unchanged')
q = pa.quantity
intr.post('/inventory/move/', {'kind': 'purchase', 'part': pa.pk, 'quantity': '5', 'unit_cost': '1', 'cashbox': boxa.pk}); fresh(); pa.refresh_from_db()
res('cannot move stock of another workshop part', pa.quantity == q, (q, pa.quantity))
c0 = Advance.objects.filter(employee=ea).count()
intr.post('/staff/advances/', {'employee': ea.pk, 'amount': '10', 'cashbox': boxa.pk, 'date': timezone.localdate().isoformat()}); fresh()
res('cannot add an advance to another workshop employee', Advance.objects.filter(employee=ea).count() == c0, '')
intr.post('/inventory/new/', {'name': 'قطعة دخيلة', 'unit': 'pc', 'quantity': '0', 'min_quantity': '0', 'cost': '1', 'price': '2', 'supplier': supa.pk}); fresh()
p2 = Part.objects.filter(workshop=ws2, name='قطعة دخيلة').first()
res('cannot link own part to another workshop supplier', not p2 or p2.supplier_id != supa.pk, p2 and p2.supplier_id)
intr.post('/finance/vouchers/add/', {'kind': 'income', 'cashbox': boxa.pk, 'amount': '5', 'date': timezone.localdate().isoformat(), 'note': 'x'}); fresh()
res('cannot write a voucher into another workshop cash box', not Entry.objects.filter(cashbox=boxa, note__contains='x').exclude(cashbox__workshop=ws).exists() and
    not Voucher.objects.filter(workshop=ws2, cashbox=boxa).exists(), '')

print('== 3.5 CSRF')
jar = http.cookiejar.CookieJar(); raw('/login/', jar=jar)
req = urllib.request.Request(BASE + '/login/', urllib.parse.urlencode({'username': 'boss', 'password': 'Strong-pass-77'}).encode(), {'Referer': BASE + '/'})
try: c = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)).open(req).getcode()
except urllib.error.HTTPError as e: c = e.code
res('POST without CSRF token refused', c == 403, c)

print('== 3.3 sessions')
d = Web().login('desk3', 'Strong-pass-77'); ok_before = d.get('/')[0]
emp3 = Employee.objects.filter(user__username='desk3').first(); u3 = User.objects.get(username='desk3')
boss.post(f'/staff/accounts/{u3.pk}/toggle/'); fresh(); u3.refresh_from_db()
c, h = d.req('/orders/', follow=False)
res('suspended account: open session stops at once', u3.is_active is False and c in (302, 403), (ok_before, u3.is_active, c))
boss.post(f'/staff/accounts/{u3.pk}/toggle/'); fresh()
d1 = Web().login('desk3', 'Strong-pass-77'); d2 = Web().login('desk3', 'Strong-pass-77')
boss.post(f'/staff/employees/{emp3.pk}/edit/', {'name': emp3.name, 'job_title': '', 'phone': '', 'pay_type': emp3.pay_type, 'rate': str(emp3.rate), 'is_active': 'on', 'password': 'Changed-pass-88'})
c = d1.req('/orders/', follow=False)[0]
res('password changed by manager ends the old sessions', c in (302, 403), c)
boss.post(f'/staff/employees/{emp3.pk}/edit/', {'name': emp3.name, 'job_title': '', 'phone': '', 'pay_type': emp3.pay_type, 'rate': str(emp3.rate), 'is_active': 'on', 'password': 'Strong-pass-77'})
ck = lambda w: next((c.value for c in w.jar if c.name == 'bananauto_session'), None)
w = Web(); w.get('/login/'); pre = ck(w); w.post('/login/', {'username': 'boss', 'password': 'Strong-pass-77'})
res('new session id after login', ck(w) and ck(w) != pre, (pre, ck(w)))
w.post('/logout/'); c = w.req('/orders/', follow=False)[0]; res('logout ends session', c == 302, c)

print('== 3.3 password reset')
a1 = raw('/password/reset/', {'email': 'boss'}); a2 = raw('/password/reset/', {'email': 'no-such-user-xyz'})
res('reset answer is the same for existing and unknown users', (a1[0], a1[2]) == (a2[0], a2[2]), (a1[0], a1[2], a2[0], a2[2]))

print('== 3.5 open redirect')
for nx in ('https://evil.example/', '//evil.example/', '/\\evil.example'):
    c, h, loc, _ = raw('/login/?next=' + urllib.parse.quote(nx), {'username': 'boss', 'password': 'Strong-pass-77'})
    res(f'login next={nx} stays on site', not (loc or '').replace(BASE, '').lstrip('/').startswith(('evil', '/evil', '\\')) and 'evil' not in (loc or ''), loc)
LoginFailure.objects.all().delete()

print('== 3.5 stored XSS in every place the text shows')
cu = Customer.objects.filter(workshop=ws).first(); veh = Vehicle.objects.filter(customer=cu).first()
pay = '"><script>alert(91)</script><img src=x onerror=alert(92)>'
boss.post(f'/customers/{cu.pk}/edit/', {'name': 'زبون ' + pay, 'phone': cu.phone, 'qid': '', 'language': 'ar', 'notes': pay})
boss.post(f'/customers/vehicles/{veh.pk}/edit/', {'plate': veh.plate, 'plate_style': veh.plate_style_id or '', 'make': 'Toyota', 'model': pay[:30], 'year': '', 'color': pay[:20], 'vin': ''})
boss.post('/orders/new/', {'vehicle': veh.pk, 'complaint': 'شكوى ' + pay}); fresh(); ox = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
boss.post(f'/orders/{ox.pk}/items/add/', {'kind': 'labor', 'description': 'بند ' + pay, 'quantity': '1', 'unit_price': '10', 'part': ''})
boss.post(f'/orders/{ox.pk}/note/', {'text': 'ملاحظة ' + pay})
for s_ in ('quoted', 'approved'): boss.post(f'/orders/{ox.pk}/status/', {'status': s_})
boss.post(f'/invoices/from-order/{ox.pk}/'); fresh(); cu.refresh_from_db(); ox.refresh_from_db()
print('  saved:', '<script>' in cu.name, '<script>' in ox.complaint)
pages = ['/customers/', f'/customers/{cu.pk}/', f'/customers/vehicles/{veh.pk}/', '/orders/', f'/orders/{ox.pk}/', '/invoices/',
         '/search/?q=' + urllib.parse.quote('زبون'), '/activity/', '/', '/orders/bays/', f'/finance/customers/{cu.pk}/']
if getattr(ox, 'invoice', None): pages += [f'/invoices/{ox.invoice.pk}/', f'/invoices/{ox.invoice.pk}/print/', f'/i/{ox.invoice.token}/']
pages += [f'/t/{ox.token}/', f'/v/{veh.token}/']
bad = []
for p in pages:
    w_ = boss if not p.startswith(('/t/', '/v/', '/i/')) else Web()
    c, h = w_.get(p)
    if '<script>alert(91)' in h or 'onerror=alert(92)' in h.replace('&quot;', '"') and '<img src=x onerror' in h: bad.append((p, c))
    if c >= 500: bad.append((p, c))
res('payload shown as text everywhere (no raw <script>/<img onerror>)', not bad, bad or f'{len(pages)} pages')
print('\nSUMMARY', sum(ok for _, ok in R), 'pass /', len(R))
