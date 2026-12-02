"""1.2: every GET route as the owner, whole-database snapshot before/after each; any change is listed."""
import hashlib, json
exec(open('perm_matrix.py').read().split("boss = Web().login('boss'")[0])   # urls, ids, concrete()
from django.apps import apps as dj2
SKIP = {'Session', 'LoginFailure', 'FormToken'}
def snap():
    fresh(); out = {}
    for m in dj2.get_models():
        if m.__name__ in SKIP or not m._meta.managed: continue
        rows = list(m._base_manager.order_by('pk').values())
        out[m._meta.label] = hashlib.md5(json.dumps(rows, default=str).encode()).hexdigest()
    return out
boss = Web().login('boss', 'Strong-pass-77')
names = [n for n in urls if n and not urls[n].startswith(('/admin', '/^media', '/logout', '/i18n', '/platform'))]
changed = []; prev = snap()
for n in names:
    u = concrete(n) if n in perms.ROUTES else re.sub(r'<[^>]+>', 'x', urls[n])
    c = boss.req(u, follow=False)[0]; now = snap()
    d = [k for k in now if now[k] != prev.get(k)]
    if d: changed.append((n, u, c, d))
    prev = now
print(len(names), 'GET routes'); [print('  CHANGED', x) for x in changed]
