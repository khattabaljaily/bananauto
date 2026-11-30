"""Password reset from the form to a working sign-in, with the mail read from the file it was written to."""
import glob, os, email, re
from qa import *
from apps.accounts.models import LoginFailure
fresh(); LoginFailure.objects.all().delete()
User.objects.filter(username='boss').update(email='owner@qa.invalid'); User.objects.filter(username='tech').update(email='')
def mails():
    out = []
    for f in sorted(glob.glob('/tmp/ba_qa/mails/*'), key=os.path.getmtime):
        for raw in open(f, 'rb').read().split(b'\n' + b'-'*79 + b'\n'):
            if raw.strip():
                m = email.message_from_bytes(raw); body = m.get_payload(decode=True) or b''
                out.append((m['To'], body.decode('utf-8', 'replace')))
    return out
def ask(who):
    n = len(mails()); w = Web(); w.get('/password/reset/'); c = w.req('/password/reset/', {'email': who}, follow=False)[0]
    return c, w.last_location, mails()[n:]
def signin(u, pw):
    w = Web(); w.get('/login/'); c, h = w.req('/login/', {'username': u, 'password': pw}, follow=False); return c, h
def link(body): return re.search(r'https?://[^\s]+/password/reset/[^\s]+', body).group()
for label, who in (('by username','boss'), ('by e-mail','OWNER@qa.invalid'), ('unknown user','nobody'), ('user without e-mail','tech')):
    c, loc, new = ask(who); print(f'{label:22} http={c} -> {loc}  mails={[t for t,_ in new]}')
c, loc, new = ask('boss'); url = link(new[0][1]); path = url.split('8765',1)[-1] if '8765' in url else '/'+url.split('/',3)[3]
print('link host:', url.split('/password')[0])
def open_link(w, path):
    c, h = w.req(path, follow=False)
    if c == 302: path = w.last_location; c, h = w.req(path, follow=False)
    return c, h, path
w = Web(); c, h, form_path = open_link(w, path); print('open link', c, 'has password fields:', 'new_password1' in h)
for a, b in (('123', '123'), ('New-pass-2026', 'different')):
    c, h = w.req(form_path, {'new_password1': a, 'new_password2': b}, follow=False); print(f'  weak/mismatch {a!r}: http={c} stays on form={"new_password1" in h}')
bad = path[:-3] + 'zz/'; print('tampered link shows form:', 'new_password1' in open_link(Web(), bad)[1])
# the person had locked themselves out first: the lock message tells them to reset the password
for i in range(5): signin('boss', f'wrong{i}')
print('locked before reset:', signin('boss', 'Strong-pass-77')[0] == 200)
other = Web().login('boss', 'Strong-pass-77') if False else None
c, h = w.req(form_path, {'new_password1': 'New-pass-2026', 'new_password2': 'New-pass-2026'}, follow=False); print('set new password http', c, w.last_location)
print('sign in with NEW password right after reset:', 'in' if signin('boss', 'New-pass-2026')[0] == 302 else 'REFUSED')
fresh(); LoginFailure.objects.all().delete()
print('sign in with OLD password:', 'in' if signin('boss', 'Strong-pass-77')[0] == 302 else 'refused')
print('link used a second time shows form:', 'new_password1' in open_link(Web(), path)[1])
n = len(mails())
for _ in range(15): ask('boss')
print('15 quick requests -> mails sent:', len(mails()) - n)
# put the password back for the other scripts
fresh(); u = User.objects.get(username='boss'); u.set_password('Strong-pass-77'); u.save(); LoginFailure.objects.all().delete()
