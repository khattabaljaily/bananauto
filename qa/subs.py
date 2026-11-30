"""Subscription payments and their cancellation, through the console, against dates worked out here."""
from datetime import timedelta
from django.utils import timezone
from qa import *
from apps.console.models import SubscriptionPayment, PlatformSettings
from apps.accounts.models import LoginFailure
fresh(); LoginFailure.objects.all().delete()
today = timezone.localdate()
root = Web().login('root','Strong-pass-77')
def new_ws(name, ends):
    w = Workshop.objects.create(name=name, approved=True, subscription_ends=ends); return w
def end(w): fresh(); w.refresh_from_db(); return w.subscription_ends
def pay(w, months=1):
    n = SubscriptionPayment.objects.count()
    root.post('/platform/payments/new/', {'workshop':w.pk,'amount':'300','months':str(months),'currency':'QAR','method':'bank','paid_on':str(today),'reference':'','note':''}); fresh()
    return SubscriptionPayment.objects.filter(workshop=w).order_by('-pk')[0]
def void(p, reason='تجربة', web=root):
    c, h = web.post(f'/platform/payments/{p.pk}/void/', {'reason':reason}); fresh(); p.refresh_from_db(); return c, msgs(h)[:1]
def show(label, got, want): print(('OK   ' if got == want else 'DIFF ') + f'{label}: got {got} expected {want}')
print('== two payments, cancel in the wrong then the right order')
w = new_ws('اشتراك-1', today + timedelta(days=10)); e0 = end(w); a = pay(w); e1 = end(w); b = pay(w)
print(' ', void(a)[1]); show('older payment stays live', a.is_void, False)
void(b, ''); show('no reason is refused', b.is_void, False)
void(b); show('newest cancelled', end(w), e1); void(a); show('then the older', end(w), e0)
print(' second cancel:', void(a)[1])
print('== 6 simultaneous cancellations of one payment')
w = new_ws('اشتراك-2', today + timedelta(days=10)); e0 = end(w); a = pay(w)
def mk():
    s = Web().login('root','Strong-pass-77'); s.get('/platform/payments/'); return lambda: s.post(f'/platform/payments/{a.pk}/void/', {'reason':'سباق'})[0]
print('  codes', parallel([mk() for _ in range(6)])); show('end date back once', end(w), e0)
print('== payment, then a FREE extension of 10 days, then the payment is cancelled')
w = new_ws('اشتراك-3', today + timedelta(days=10)); e0 = end(w); a = pay(w); root.post(f'/platform/workshops/{w.pk}/extend/', {'days':'10'}); void(a)
show('only the free days remain', end(w), e0 + timedelta(days=10))
print('== workshop expired 60 days ago (locked), pays by mistake, payment cancelled')
w = new_ws('اشتراك-4', today - timedelta(days=60)); e0 = end(w); a = pay(w); void(a); show('end date as before the payment', end(w), e0)
print('== brand-new workshop without an end date')
w = new_ws('اشتراك-5', None); a = pay(w); void(a); show('no end date again', end(w), None)
print('== who may cancel / enter a workshop / delete one')
from apps.console.perms import KEYS
for i, perm in enumerate(('support','billing','workshops','login_as')):
    u = f'staff_{perm}'; User.objects.filter(username=u).exists() or User.objects.create_user(u, password='Strong-pass-77', platform_perms=[perm])
w = new_ws('اشتراك-6', today + timedelta(days=10)); a = pay(w); target = Workshop.objects.get(name='ورشة المراجعة')
for who in ('staff_support','staff_billing','staff_workshops','staff_login_as','boss'):
    s = Web().login(who,'Strong-pass-77')
    c1 = s.req(f'/platform/payments/{a.pk}/void/', {'reason':'x y z'}, follow=False)[0]
    c2 = s.req(f'/platform/workshops/{target.pk}/login-as/', {'password':'Strong-pass-77'}, follow=False)[0]
    c3 = s.req(f'/platform/workshops/{target.pk}/delete/', {'name':target.name,'password':'Strong-pass-77'}, follow=False)[0]
    fresh(); a.refresh_from_db(); print(f'  {who:16} void={c1} login_as={c2} delete={c3} | payment cancelled={a.is_void} workshop still there={Workshop.objects.filter(pk=target.pk).exists()}')
    if a.is_void: a = pay(w)
