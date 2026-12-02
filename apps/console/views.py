"""Platform console (platform staff only). Workshop users never reach these pages; see tenant_views.py for their side."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.core.management import call_command
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.core.decorators import platform_required, superuser_required
from apps.core.mail import send_workshop_mail
from apps.core.models import Workshop
from apps.workorders import ai
from apps.workorders.models import AiRequest, Diagnosis, WorkOrder
from . import services
from .forms import (BroadcastForm, DeleteWorkshopForm, LoginAsForm, PaymentForm, ReplyForm, SettingsForm, StaffForm, VoidForm,
                    WorkshopCreateForm, WorkshopEditForm)
from .middleware import IMPERSONATOR_KEY
from .models import AdminLog, Broadcast, PlatformSettings, QuoteRequest, SubscriptionPayment, Ticket, TicketMessage
from .perms import PERMS

ACTIONS = {
    'workshop_new': gettext_lazy('إنشاء ورشة'), 'workshop_approve': gettext_lazy('الموافقة على ورشة'),
    'workshop_reject': gettext_lazy('رفض طلب تسجيل'), 'workshop_delete': gettext_lazy('حذف ورشة'), 'workshop_edit': gettext_lazy('تعديل ورشة'),
    'workshop_suspend': gettext_lazy('إيقاف ورشة'), 'workshop_activate': gettext_lazy('تفعيل ورشة'),
    'workshop_extend': gettext_lazy('تمديد مجاني'), 'workshop_export': gettext_lazy('تنزيل بيانات ورشة'),
    'payment': gettext_lazy('تسجيل دفعة'), 'payment_void': gettext_lazy('إلغاء دفعة'),
    'login_as': gettext_lazy('دخول بصفة الورشة'), 'ticket_reply': gettext_lazy('رد على تذكرة'),
    'ticket_close': gettext_lazy('إغلاق تذكرة'), 'ticket_reopen': gettext_lazy('إعادة فتح تذكرة'),
    'broadcast': gettext_lazy('إرسال تعميم'), 'settings': gettext_lazy('تعديل إعدادات المنصة'),
    'staff_new': gettext_lazy('إضافة عضو طاقم'), 'staff_edit': gettext_lazy('تعديل عضو طاقم'),
    'backup': gettext_lazy('نسخة احتياطية'), 'backup_download': gettext_lazy('تنزيل نسخة احتياطية'),
    'quote_handled': gettext_lazy('معالجة طلب عرض سعر'),
}


def _month_start(day=None):
    return (day or timezone.localdate()).replace(day=1)


def _ai_cost(workshop=None, since=None):
    """(calls, estimated USD) since ``since`` (default: start of this month), optionally for one workshop."""
    start = since or timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    d = Diagnosis.objects.filter(created_at__gte=start)
    a = AiRequest.objects.filter(created_at__gte=start)
    if workshop:
        d, a = d.filter(order__workshop=workshop), a.filter(workshop=workshop)
    cost = 0.0
    for provider, (pin, pout) in (('anthropic', settings.AI_PRICE_PER_MTOK), ('deepseek', settings.AI_PRICE_DEEPSEEK)):
        dd, aa = d.filter(provider=provider), a.filter(provider=provider)
        tin = (dd.aggregate(s=Sum('input_tokens'))['s'] or 0) + (aa.aggregate(s=Sum('input_tokens'))['s'] or 0)
        tout = (dd.aggregate(s=Sum('output_tokens'))['s'] or 0) + (aa.aggregate(s=Sum('output_tokens'))['s'] or 0)
        cost += tin * pin / 1e6 + tout * pout / 1e6
    return d.count() + a.count(), round(cost, 2)


def _rows(qs=None):
    """Every workshop with its state, owner, usage and last activity."""
    cfg = PlatformSettings.get()
    today = timezone.localdate()
    month = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    qs = (qs or Workshop.objects.all()).annotate(
        n_users=Count('users', distinct=True), last_login=Max('users__last_login')).order_by('-created_at')
    paid = set(SubscriptionPayment.objects.filter(voided_at__isnull=True).values_list('workshop_id', flat=True))
    orders = dict(WorkOrder.objects.values_list('workshop').annotate(n=Count('id')))
    orders_month = dict(WorkOrder.objects.filter(created_at__gte=month).values_list('workshop').annotate(n=Count('id')))
    owners = {}
    for u in User.objects.filter(role='owner', workshop__isnull=False).order_by('id'):
        owners.setdefault(u.workshop_id, u)
    rows = []
    for w in qs:
        if not w.approved:
            st = 'pending'
        elif not w.is_active:
            st = 'suspended'
        elif w.subscription_ends is None or w.subscription_ends >= today:
            st = 'active' if w.pk in paid or w.subscription_ends is None else 'trial'
        else:
            st = 'grace' if today <= w.subscription_ends + timedelta(days=cfg.grace_days) else 'locked'
        rows.append({'w': w, 'state': st, 'state_label': services.STATES[st], 'owner': owners.get(w.pk),
                     'orders': orders.get(w.pk, 0), 'orders_month': orders_month.get(w.pk, 0),
                     'days_left': (w.subscription_ends - today).days if w.subscription_ends else None})
    return rows



# ── charts (plain SVG built here, no JS library) ─────────────────────
STATE_COLORS = {'pending': '#8d6bff', 'trial': '#3b9bff', 'active': '#2ee08a', 'grace': '#ffb81f', 'locked': '#ff5a4d', 'suspended': '#8b9ab0'}


def _nice_max(v):
    """Round a maximum up to 1, 2, 2.5, 5 or 10 times a power of ten so the grid lines land on clean numbers."""
    if v <= 0:
        return 1
    mag = 10 ** (len(str(int(v))) - 1) if v >= 1 else 1
    for step in (1, 2, 2.5, 5, 10):
        if v <= step * mag:
            return step * mag
    return 10 * mag


def _short(v):
    v = float(v)
    return f'{v / 1000:.1f}k'.replace('.0k', 'k') if v >= 1000 else f'{v:g}'


def _bars(points, unit='', w=460, h=210):
    """Vertical bars: ``points`` is [(axis label, full label, value)]. Returns the geometry for _barchart.html: bars with a
    rounded data end anchored on the baseline, three recessive grid lines, and a full-height hit area per column (tooltip)."""
    pl, pr, pt, pb = 46, 6, 10, 26
    top = _nice_max(max((float(p[2]) for p in points), default=0))
    iw, ih = w - pl - pr, h - pt - pb
    step = iw / max(len(points), 1)
    bw = min(step * 0.6, 34)
    bars = []
    for i, (axis, full, v) in enumerate(points):
        v = float(v)
        bh = ih * v / top
        x, y = pl + i * step + (step - bw) / 2, pt + ih - bh
        r = min(4, bw / 2, bh)
        d = (f'M{x:.1f},{y + bh:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}H{x + bw - r:.1f}Q{x + bw:.1f},{y:.1f} {x + bw:.1f},{y + r:.1f}V{y + bh:.1f}Z'
             if bh > 0.5 else '')
        bars.append({'d': d, 'cx': f'{pl + i * step + step / 2:.1f}', 'hx': f'{pl + i * step:.1f}', 'hw': f'{step:.1f}', 'axis': axis,
                     'tip': f'{full}: {v:,.0f} {unit}'.strip(), 'full': full, 'v': v, 'last': i == len(points) - 1})
    grid = [{'y': f'{pt + ih - ih * f:.1f}', 'label': _short(top * f)} for f in (0, .5, 1)]
    return {'w': w, 'h': h, 'bars': bars, 'grid': grid, 'pl': pl, 'pr': w - pr, 'base': f'{pt + ih:.1f}', 'ytext': h - 8,
            'total': sum(b['v'] for b in bars), 'unit': unit, 'hit_h': f'{ih:.1f}', 'hit_y': pt}


def _months(n=12):
    first = _month_start()
    out = [first]
    for _i in range(n - 1):
        out.append(_month_start(out[-1] - timedelta(days=1)))
    return out[::-1]


def _charts(rows):
    months = _months(12)
    since = timezone.make_aware(datetime.combine(months[0], time.min))
    label = lambda m: (m.strftime('%m'), m.strftime('%Y-%m'))
    # revenue: the currency with most money in it (a single axis; other currencies are in the reports)
    live = list(SubscriptionPayment.objects.filter(voided_at__isnull=True, paid_on__gte=months[0]).values_list('paid_on', 'amount', 'currency'))
    by_cur = defaultdict(float)
    for _d, a, c in live:
        by_cur[c] += float(a)
    cur = max(by_cur, key=by_cur.get) if by_cur else 'QAR'
    rev = defaultdict(float)
    for d, a, c in live:
        if c == cur:
            rev[_month_start(d)] += float(a)
    new_ws, orders = defaultdict(int), defaultdict(int)
    for c in Workshop.objects.filter(created_at__gte=since).values_list('created_at', flat=True):
        new_ws[_month_start(timezone.localtime(c).date())] += 1
    for c in WorkOrder.objects.filter(created_at__gte=since).values_list('created_at', flat=True):
        orders[_month_start(timezone.localtime(c).date())] += 1
    series = lambda data, unit='', w=460, h=210: _bars([(label(m)[0], label(m)[1], data.get(m, 0)) for m in months], unit, w, h)
    counts = defaultdict(int)
    for r in rows:
        counts[r['state']] += 1
    total = sum(counts.values())
    ring, off = [], 0.0
    for k in STATE_COLORS:
        if counts[k]:
            share = counts[k] * 100 / total
            ring.append({'k': k, 'label': services.STATES[k], 'n': counts[k], 'c': STATE_COLORS[k], 'dash': f'{max(share - 1.2, 0.8):.1f} 100',
                         'off': f'{-off:.1f}', 'pct': round(share)})
            off += share
    top = sorted(rows, key=lambda r: -r['orders_month'])[:6]
    peak = max((r['orders_month'] for r in top), default=0) or 1
    return {'rev': series(rev, cur, 1200, 230), 'rev_m': series(rev, cur), 'new_ws': series(new_ws), 'orders': series(orders), 'ring': ring, 'ring_total': total, 'cur': cur,
            'top': [{'w': r['w'], 'n': r['orders_month'], 'pct': round(r['orders_month'] * 100 / peak)} for r in top if r['orders_month']]}


# ── dashboard ────────────────────────────────────────────────────────
@platform_required
def home(request):
    rows = _rows()
    today = timezone.localdate()
    by_state = defaultdict(int)
    for r in rows:
        by_state[r['state']] += 1
    live = SubscriptionPayment.objects.filter(voided_at__isnull=True)
    month_rev = live.filter(paid_on__gte=_month_start()).values('currency').annotate(s=Sum('amount')).order_by('currency')
    calls, cost = _ai_cost()
    expiring = [r for r in rows if r['state'] in ('trial', 'active') and r['days_left'] is not None and r['days_left'] <= 7]
    # one list for what needs a call today: locked first, then grace, then the ones ending soonest
    order = {'locked': 0, 'grace': 1}
    attention = sorted([r for r in rows if r['state'] in order] + expiring,
                       key=lambda r: (order.get(r['state'], 2), r['w'].subscription_ends or today))
    return render(request, 'console/home.html', {
        'total': len(rows), 'by_state': by_state, 'month_rev': month_rev, 'ai_calls': calls, 'ai_cost': cost,
        'new_month': sum(1 for r in rows if r['w'].created_at.date() >= _month_start()),
        'orders_month': sum(r['orders_month'] for r in rows), 'expiring_n': len(expiring), 'attention': attention,
        'recent_payments': live.select_related('workshop')[:6] if request.user.has_platform_perm('billing') else None,
        'recent_workshops': rows[:6], 'pending': [r for r in rows if r['state'] == 'pending'], 'open_tickets': Ticket.objects.filter(status='open').count(),
        'new_quotes': QuoteRequest.objects.filter(handled=False).count(), 'today': today,
        'charts': _charts(rows), 't_rev': _('دخل الاشتراكات شهرياً'), 't_orders': _('أوامر الشغل في كل الورش شهرياً'), 't_new': _('ورش جديدة شهرياً'), 'can_billing': request.user.has_platform_perm('billing'), 'can_workshops': request.user.has_platform_perm('workshops'),
        'can_support': request.user.has_platform_perm('support')})


# ── workshops ────────────────────────────────────────────────────────
@platform_required(perm='workshops')
def workshops(request):
    rows = _rows()
    st = request.GET.get('state')
    if st in services.STATES:
        rows = [r for r in rows if r['state'] == st]
    return render(request, 'console/workshops.html', {'rows': rows, 'states': services.STATES, 'cur_state': st})


@platform_required(perm='workshops')
def workshop_new(request):
    form = WorkshopCreateForm(request.POST or None, initial={'trial_days': PlatformSettings.get().trial_days})
    if request.method == 'POST' and form.is_valid():
        ws = form.save()
        services.log(request, 'workshop_new', ws, form.cleaned_data['username'])
        messages.success(request, _('تم إنشاء الورشة وحساب مالكها.'))
        return redirect('platform:workshop', pk=ws.pk)
    return render(request, 'console/form.html', {'form': form, 'title': _('ورشة جديدة'), 'back': 'platform:workshops'})


@platform_required(perm='workshops')
def workshop_detail(request, pk):
    w = get_object_or_404(Workshop, pk=pk)
    form = WorkshopEditForm(request.POST or None, instance=w)
    if request.method == 'POST' and form.is_valid():
        changed = ', '.join(form.changed_data)
        form.save()
        if changed:
            services.log(request, 'workshop_edit', w, changed)
        messages.success(request, _('تم حفظ بيانات الورشة.'))
        return redirect('platform:workshop', pk=w.pk)
    row = _rows(Workshop.objects.filter(pk=w.pk))[0]
    calls, cost = _ai_cost(w)
    return render(request, 'console/workshop.html', {
        'w': w, 'row': row, 'form': form, 'ai_calls': calls, 'ai_cost': cost, 'ai_used': ai.used_this_month(w),
        'lock_on': services.lock_date(w),
        'payments': w.payments.all() if request.user.has_platform_perm('billing') else None,
        'tickets': w.tickets.all()[:10] if request.user.has_platform_perm('support') else None,
        'log': AdminLog.objects.filter(workshop=w).select_related('user')[:15], 'actions': ACTIONS,
        'login_form': LoginAsForm() if request.user.has_platform_perm('login_as') else None,
        'delete_form': DeleteWorkshopForm(auto_id='del_%s') if request.user.is_superuser else None})


@platform_required(perm='workshops')
@require_POST
def workshop_approve(request, pk):
    """Let a self-registered workshop in. Its trial starts now, not when it signed up, so waiting does not use it up."""
    w = get_object_or_404(Workshop, pk=pk, approved=False)
    w.approved = True
    w.subscription_ends = timezone.localdate() + timedelta(days=PlatformSettings.get().trial_days)
    w.save(update_fields=['approved', 'subscription_ends'])
    services.log(request, 'workshop_approve', w, f'trial until {w.subscription_ends}')
    send_workshop_mail('activated', w, date=w.subscription_ends, days=PlatformSettings.get().trial_days)
    messages.success(request, _('تمت الموافقة على «%(n)s» وبدأت تجربتها.') % {'n': w.name})
    return redirect(request.POST.get('next') if request.POST.get('next', '').startswith('/platform/') else 'platform:home')


@platform_required(perm='workshops')
@require_POST
def workshop_reject(request, pk):
    """Refuse a sign-up that was never approved: the workshop and its owner's account are removed (nothing was ever entered)."""
    w = get_object_or_404(Workshop, pk=pk, approved=False)
    owner = User.objects.filter(workshop=w, role='owner').order_by('id').first()
    mail_to = (owner.email, owner.username, w.name) if owner and owner.email else None   # the account is deleted below
    services.log(request, 'workshop_reject', None, f'{w.name} · {owner.username if owner else ""} · {w.phone}')
    services.purge_workshop(w)
    if mail_to:
        send_workshop_mail('rejected', mail_to[2], to=mail_to[0], user=mail_to[1])
    messages.success(request, _('رُفض الطلب وحُذف الحساب.'))
    return redirect('platform:home')


@platform_required(perm='workshops')
@require_POST
def workshop_toggle(request, pk):
    w = get_object_or_404(Workshop, pk=pk)
    w.is_active = not w.is_active
    w.save(update_fields=['is_active'])
    services.log(request, 'workshop_activate' if w.is_active else 'workshop_suspend', w)
    if w.approved:
        send_workshop_mail('reactivated' if w.is_active else 'suspended', w)
    return redirect(request.POST.get('next') if request.POST.get('next', '').startswith('/platform/') else 'platform:workshops')


@platform_required(perm='workshops')
@require_POST
def workshop_extend(request, pk):
    """A free extension (goodwill, a late transfer): days are added without a payment and the log says so."""
    w = get_object_or_404(Workshop, pk=pk)
    try:
        days = max(1, min(int(request.POST.get('days', 7)), 90))
    except ValueError:
        days = 7
    base = max(w.subscription_ends or timezone.localdate(), timezone.localdate())
    w.subscription_ends = base + timedelta(days=days)
    w.save(update_fields=['subscription_ends'])
    services.log(request, 'workshop_extend', w, f'+{days} → {w.subscription_ends}')
    send_workshop_mail('extended', w, days=days, date=w.subscription_ends)
    messages.success(request, _('تم التمديد حتى %(d)s.') % {'d': w.subscription_ends})
    return redirect('platform:workshop', pk=w.pk)


@superuser_required
@require_POST
def workshop_delete(request, pk):
    """Delete a workshop with everything in it. Only the platform owner, who must type the workshop's name and their own
    password. A ZIP of the workshop's data is saved on the server first, and the platform's payment history stays."""
    from apps.core.ops_views import build_export
    w = get_object_or_404(Workshop, pk=pk)
    form = DeleteWorkshopForm(request.POST)
    if not form.is_valid() or form.cleaned_data['name'].strip() != w.name:
        messages.error(request, _('اسم الورشة غير مطابق.'))
        return redirect('platform:workshop', pk=w.pk)
    if not request.user.check_password(form.cleaned_data['password']):
        messages.error(request, _('كلمة المرور غير صحيحة.'))
        return redirect('platform:workshop', pk=w.pk)
    keep = Path(settings.BASE_DIR) / 'backups' / 'deleted-workshops'
    keep.mkdir(parents=True, exist_ok=True)
    saved = keep / f'ws{w.pk}-{timezone.localtime():%Y%m%d-%H%M%S}.zip'
    saved.write_bytes(build_export(w))
    name, n_users, n_orders = w.name, w.users.count(), WorkOrder.objects.filter(workshop=w).count()
    try:
        with transaction.atomic():
            services.log(request, 'workshop_delete', None, f'{name} (#{w.pk}): {n_users} users, {n_orders} orders; data saved in {saved.name}')
            services.purge_workshop(w)
    except Exception as e:   # noqa: BLE001 — everything was rolled back; say why instead of a server error page
        messages.error(request, _('تعذّر حذف الورشة ولم يتغير شيء: %(e)s') % {'e': e})
        return redirect('platform:workshop', pk=w.pk)
    messages.success(request, _('حُذفت الورشة «%(n)s». حُفظت نسخة من بياناتها على الخادم.') % {'n': name})
    return redirect('platform:workshops')


@platform_required
def workshop_export(request, pk):
    from django.core.exceptions import PermissionDenied
    from apps.core.ops_views import build_export
    if not (request.user.has_platform_perm('workshops') or request.user.has_platform_perm('system')):
        raise PermissionDenied
    w = get_object_or_404(Workshop, pk=pk)
    services.log(request, 'workshop_export', w)
    resp = HttpResponse(build_export(w), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="banan-auto-ws{w.pk}-{timezone.localdate():%Y%m%d}.zip"'
    return resp


@platform_required(perm='login_as')
@require_POST
def login_as(request, pk):
    """Enter a workshop as its owner, to help them. The admin's password is asked again; the workshop's activity log
    and the admin log both record it; a bar on every page leads back to the console."""
    w = get_object_or_404(Workshop, pk=pk)
    form = LoginAsForm(request.POST)
    if not form.is_valid() or not request.user.check_password(form.cleaned_data['password']):
        messages.error(request, _('كلمة المرور غير صحيحة.'))
        return redirect('platform:workshop', pk=w.pk)
    owner = User.objects.filter(workshop=w, role='owner', is_active=True).order_by('id').first()
    if owner is None:
        messages.error(request, _('لا يوجد مالك نشط لهذه الورشة.'))
        return redirect('platform:workshop', pk=w.pk)
    admin = request.user
    services.log(request, 'login_as', w, owner.username)
    from apps.core.models import ActivityLog
    ActivityLog.objects.create(workshop=w, user=owner, action='platform_login', target=admin.username,
                               detail=_('دخول من فريق بنان للمساعدة'))
    login(request, owner, backend='django.contrib.auth.backends.ModelBackend')   # a fresh session
    request.session[IMPERSONATOR_KEY] = admin.pk
    return redirect('dashboard')


def login_as_return(request):
    """Back from a workshop to the console (no platform check: the session belongs to the workshop owner now)."""
    admin_id = request.session.get(IMPERSONATOR_KEY)
    admin = User.objects.filter(pk=admin_id, is_active=True).first() if admin_id else None
    if admin is None or not admin.has_platform_perm('login_as'):
        return redirect('dashboard')
    ws_id = request.user.workshop_id if request.user.is_authenticated else None
    login(request, admin, backend='django.contrib.auth.backends.ModelBackend')
    return redirect('platform:workshop', pk=ws_id) if ws_id else redirect('platform:home')


# ── subscriptions & payments ─────────────────────────────────────────
@platform_required(perm='billing')
def payments(request):
    qs = SubscriptionPayment.objects.select_related('workshop', 'created_by')
    if request.GET.get('ws'):
        qs = qs.filter(workshop_id=request.GET['ws'])
    return render(request, 'console/payments.html', {'items': qs[:1000]})


@platform_required(perm='billing')
def payment_new(request):
    initial = {}
    if request.GET.get('ws'):
        w = Workshop.objects.filter(pk=request.GET['ws']).first()
        if w:
            initial = {'workshop': w, 'currency': w.currency}
    form = PaymentForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        p = services.record_payment(d['workshop'], request.user, d['amount'], d['months'], d['currency'], d['method'],
                                    d['paid_on'], d['reference'], d['note'])
        services.log(request, 'payment', p.workshop, f'{p.number} {p.amount} {p.currency} · {p.months} → {p.period_end}')
        send_workshop_mail('payment', p.workshop, number=p.number, amount='%s %s' % (p.amount, p.currency), months=p.months, date=p.period_end)
        messages.success(request, _('تم تسجيل الدفعة %(n)s، والاشتراك ساري حتى %(d)s.') % {'n': p.number, 'd': p.period_end})
        return redirect('platform:receipt', pk=p.pk)
    return render(request, 'console/form.html', {'form': form, 'title': _('تسجيل دفعة اشتراك'), 'back': 'platform:payments',
                                                 'hint': _('السعر حسب الاتفاق مع الورشة. الدفعة تمدّد الاشتراك من نهاية الفترة الحالية (أو من اليوم إن كانت انتهت).')})


@platform_required(perm='billing')
def receipt(request, pk):
    p = get_object_or_404(SubscriptionPayment.objects.select_related('workshop', 'created_by'), pk=pk)
    return render(request, 'console/receipt.html', {'p': p, 'void_form': VoidForm(), 'console': True})


@platform_required(perm='billing')
@require_POST
def payment_void(request, pk):
    p = get_object_or_404(SubscriptionPayment, pk=pk)
    form = VoidForm(request.POST)
    if not form.is_valid():
        messages.error(request, _('اكتب سبب الإلغاء.'))
        return redirect('platform:receipt', pk=p.pk)
    try:
        services.void_payment(p, request.user, form.cleaned_data['reason'])
    except services.CannotVoid as e:
        messages.error(request, str(e))
        return redirect('platform:receipt', pk=p.pk)
    services.log(request, 'payment_void', p.workshop, f'{p.number}: {form.cleaned_data["reason"]}')
    messages.success(request, _('أُلغيت الدفعة وأُعيدت نهاية الاشتراك.'))
    return redirect('platform:receipt', pk=p.pk)


# ── reports ──────────────────────────────────────────────────────────
@platform_required(perm='billing')
def reports(request):
    today = timezone.localdate()
    months = [_month_start(today)]
    for _i in range(11):
        months.append(_month_start(months[-1] - timedelta(days=1)))
    months.reverse()
    live = SubscriptionPayment.objects.filter(voided_at__isnull=True, paid_on__gte=months[0])
    rev = defaultdict(lambda: defaultdict(int))
    currencies = set()
    for p in live:
        rev[_month_start(p.paid_on)][p.currency] += p.amount
        currencies.add(p.currency)
    new_ws = defaultdict(int)
    since = timezone.make_aware(datetime.combine(months[0], time.min))
    for created in Workshop.objects.filter(created_at__gte=since).values_list('created_at', flat=True):
        new_ws[_month_start(timezone.localtime(created).date())] += 1
    currencies = sorted(currencies) or ['QAR']
    table = [{'month': m, 'rev': [rev[m].get(c, 0) for c in currencies], 'new': new_ws[m]} for m in months]
    totals = [sum(r['rev'][i] for r in table) for i in range(len(currencies))]
    rows = _rows()
    since = timezone.now() - timedelta(days=30)
    quiet = [r for r in rows if r['state'] not in ('suspended',) and (r['w'].last_login is None or r['w'].last_login < since)]
    return render(request, 'console/reports.html', {'table': table, 'currencies': currencies, 'totals': totals,
                                                    'quiet': quiet, 'rows': rows})


@platform_required(perm='workshops')
def ai_usage(request):
    month = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    items = []
    for w in Workshop.objects.order_by('name'):
        calls, cost = _ai_cost(w, month)
        items.append({'w': w, 'calls': calls, 'cost': cost, 'used': ai.used_this_month(w)})
    calls, cost = _ai_cost(None, month)
    return render(request, 'console/ai.html', {'items': sorted(items, key=lambda i: -i['cost']), 'calls': calls, 'cost': cost})


# ── support ──────────────────────────────────────────────────────────
@platform_required(perm='support')
def tickets(request):
    st = request.GET.get('status', 'open')
    qs = Ticket.objects.select_related('workshop', 'created_by').annotate(n=Count('messages'))
    if st in ('open', 'answered', 'closed'):
        qs = qs.filter(status=st)
    counts = dict(Ticket.objects.values_list('status').annotate(n=Count('id')))
    return render(request, 'console/tickets.html', {'items': qs[:500], 'cur': st, 'counts': counts, 'statuses': Ticket.STATUSES})


@platform_required(perm='support')
def ticket(request, pk):
    t = get_object_or_404(Ticket.objects.select_related('workshop'), pk=pk)
    form = ReplyForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        m = form.save(commit=False)
        m.ticket, m.author, m.from_platform = t, request.user, True
        m.save()
        t.status = 'answered'
        t.save(update_fields=['status', 'updated_at'])
        services.log(request, 'ticket_reply', t.workshop, f'#{t.pk} {t.subject}')
        messages.success(request, _('أُرسل الرد للورشة.'))
        return redirect('platform:ticket', pk=t.pk)
    return render(request, 'console/ticket.html', {'t': t, 'msgs': t.messages.select_related('author'), 'form': form})


@platform_required(perm='support')
@require_POST
def ticket_status(request, pk):
    t = get_object_or_404(Ticket, pk=pk)
    close = t.status != 'closed'
    t.status = 'closed' if close else 'open'
    t.save(update_fields=['status', 'updated_at'])
    services.log(request, 'ticket_close' if close else 'ticket_reopen', t.workshop, f'#{t.pk}')
    return redirect('platform:ticket', pk=t.pk)


@platform_required(perm='support')
def quotes(request):
    return render(request, 'console/quotes.html', {'items': QuoteRequest.objects.select_related('handled_by')[:500]})


@platform_required(perm='support')
@require_POST
def quote_handled(request, pk):
    q = get_object_or_404(QuoteRequest, pk=pk)
    q.handled, q.handled_by = not q.handled, request.user
    q.save(update_fields=['handled', 'handled_by'])
    if q.handled:
        services.log(request, 'quote_handled', None, f'{q.workshop_name} · {q.phone}')
    return redirect('platform:quotes')


# ── broadcasts ───────────────────────────────────────────────────────
@platform_required(perm='broadcasts')
def broadcasts(request):
    form = BroadcastForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        to = form.recipients()
        if not to:
            messages.error(request, _('لا توجد ورش تطابق هذا الاختيار.'))
        else:
            b = form.save(commit=False)
            b.created_by = request.user
            b.save()
            b.workshops.set(to)
            services.log(request, 'broadcast', None, f'{b.title} → {len(to)}')
            messages.success(request, _('أُرسل التعميم إلى %(n)s ورشة.') % {'n': len(to)})
            return redirect('platform:broadcasts')
    items = Broadcast.objects.select_related('created_by').annotate(n=Count('workshops', distinct=True), r=Count('reads', distinct=True))[:200]
    return render(request, 'console/broadcasts.html', {'form': form, 'items': items})


# ── platform staff (superuser only) ──────────────────────────────────
@superuser_required
def staff(request):
    people = User.objects.filter(workshop__isnull=True).filter(Q(is_superuser=True) | ~Q(platform_perms=[])).order_by('-is_superuser', 'username')
    labels = dict(PERMS)
    for u in people:
        u.perm_labels = [labels[p] for p in (u.platform_perms or []) if p in labels]
    return render(request, 'console/staff.html', {'people': people})


@superuser_required
def staff_edit(request, pk=None):
    u = get_object_or_404(User, pk=pk, workshop__isnull=True, is_superuser=False) if pk else None
    form = StaffForm(request.POST or None, instance=u)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        services.log(request, 'staff_edit' if u else 'staff_new', None, f'{saved.username}: {", ".join(saved.platform_perms)}')
        messages.success(request, _('تم حفظ عضو الطاقم.'))
        return redirect('platform:staff')
    return render(request, 'console/form.html', {'form': form, 'title': _('تعديل عضو طاقم') if u else _('عضو طاقم جديد'),
                                                 'back': 'platform:staff',
                                                 'hint': _('طاقم المنصة يدير المنصة فقط، ولا يرى إلا الأقسام المختارة. حسابات الورش تُدار من داخل كل ورشة.')})


# ── system ───────────────────────────────────────────────────────────
@platform_required(perm='system')
def platform_settings(request):
    cfg = PlatformSettings.get()
    form = SettingsForm(request.POST or None, instance=cfg)
    if request.method == 'POST' and form.is_valid():
        changed = ', '.join(form.changed_data)
        form.save()
        if changed:
            services.log(request, 'settings', None, changed)
        messages.success(request, _('تم حفظ إعدادات المنصة.'))
        return redirect('platform:settings')
    return render(request, 'console/settings.html', {'form': form})


@platform_required(perm='system')
def admin_log(request):
    qs = AdminLog.objects.select_related('user', 'workshop')
    return render(request, 'console/log.html', {'items': qs[:1000], 'actions': ACTIONS})


def _backup_dir():
    return Path(settings.BASE_DIR) / 'backups'


@platform_required(perm='system')
def backups(request):
    d = _backup_dir()
    files = []
    if d.is_dir():
        for f in sorted(d.glob('banan-*.json.gz'), reverse=True)[:60]:
            media = f.with_name(f.name.replace('.json.gz', '.media.tar.gz'))
            files.append({'name': f.name, 'size': f.stat().st_size, 'when': datetime.fromtimestamp(f.stat().st_mtime),
                          'media': media.name if media.exists() else '', 'media_size': media.stat().st_size if media.exists() else 0})
    return render(request, 'console/backups.html', {'files': files, 'workshops': Workshop.objects.order_by('name')})


@platform_required(perm='system')
@require_POST
def backup_create(request):
    try:
        call_command('backup', keep=30, verbosity=0)
    except Exception as e:   # noqa: BLE001 — shown to the admin, never swallowed silently
        messages.error(request, _('تعذّر إنشاء النسخة: %(e)s') % {'e': e})
        return redirect('platform:backups')
    services.log(request, 'backup')
    messages.success(request, _('تم إنشاء نسخة احتياطية كاملة.'))
    return redirect('platform:backups')


@superuser_required
def backup_download(request, name):
    d = _backup_dir()
    f = d / name
    if '/' in name or not name.startswith('banan-') or not f.is_file() or f.resolve().parent != d.resolve():
        raise Http404
    services.log(request, 'backup_download', None, name)
    return FileResponse(open(f, 'rb'), as_attachment=True, filename=name)
