import json
exec(open('perm_matrix.py').read().split("boss = Web().login('boss'")[0])
import qa; qa.BASE = 'http://127.0.0.1:8766'
from qa import Web as W
LoginFailure.objects.all().delete()
users = {'owner': ('boss', 'Strong-pass-77'), 'office': ('desk3', 'Strong-pass-77'), 'tech': ('tech', 'Strong-pass-77'), 'platform': ('root', None)}
fresh(); root = User.objects.get(username='root'); root.set_password('Strong-pass-77'); root.save(); users['platform'] = ('root', 'Strong-pass-77')
ckname = 'bananauto_session'
sessions, pages = {}, {}
inv_any = Invoice.objects.filter(workshop=ws).order_by('-pk').first(); vv = Vehicle.objects.filter(workshop=ws).first()
oo = WorkOrder.objects.filter(workshop=ws).order_by('-pk').first(); cl = InsuranceClaim.objects.filter(workshop=ws).first()
public = [('login', '/login/'), ('register', '/register/'), ('reset', '/password/reset/'), ('reset-sent', '/password/reset/sent/'),
          ('verify-invoice', f'/i/{inv_any.token}/'), ('passport', f'/v/{vv.token}/'), ('track', f'/t/{oo.token}/'),
          ('sos', f'/v/{vv.token}/sos/'), ('valet', f'/v/{vv.token}/valet/'), ('workshop-page', f'/w/{ws.slug}/'),
          ('quote', '/quote/'), ('offline', '/offline/'), ('missing-404', '/no-such-page-kt/')]
if cl: public.append(('claim', f'/c/{cl.token}/'))
for role, (u, p) in users.items():
    w = W().login(u, p); sessions[role] = {ckname: next(c.value for c in w.jar if c.name == ckname)}
    lst = []
    for name, path in urls.items():
        if not name or path.startswith(('/admin', '/^media', '/logout', '/i18n', '/sig/')) or 'export' in name: continue
        if role != 'platform' and path.startswith('/platform'): continue
        if role == 'platform' and not path.startswith('/platform'): continue
        u_ = concrete(name) if name in perms.ROUTES else re.sub(r'<[^>]+>', '1', path)
        c = w.req(u_, follow=False)[0]
        if c == 200: lst.append([name.replace(':', '_'), u_])
    pages[role] = lst; print(role, len(lst))
pages['anon'] = [[n, u] for n, u in public]; sessions['anon'] = {}
cfg = {'base': 'http://127.0.0.1:8766', 'sessions': sessions, 'pages': pages, 'expect_status': {'missing-404': 404},
       'allow_text': ['English', 'العربية', 'ع العربية', 'EN', 'boss', 'root', 'QATAR', 'BANAN', 'QAR', 'Toyota', 'Camry', 'OBD', 'PDF', 'Kia', 'VIN', 'Excel', 'CSV', 'WhatsApp'],
       'settle_ms': 400}
json.dump(cfg, open('/tmp/ba_qa/sweep_base.json', 'w'), ensure_ascii=False, indent=1)
print('total page-role', sum(len(v) for v in pages.values()))
