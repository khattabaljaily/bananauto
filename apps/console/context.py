from datetime import timedelta

from django.utils import timezone

from .middleware import IMPERSONATOR_KEY


def console(request):
    """Banners and badges for the platform rules: announcement bar, subscription warnings, unread platform notices,
    answered tickets, the "signed in as this workshop" bar, and the console's own badges for platform staff."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import Broadcast, PlatformSettings, QuoteRequest, Ticket
    ws = getattr(request, 'workshop', None)
    if ws is None:
        if not user.is_platform_staff:
            return {}
        ctx = {}
        if user.has_platform_perm('workshops'):
            from apps.core.models import Workshop
            ctx['con_pending'] = Workshop.objects.filter(approved=False).count()
        if user.has_platform_perm('support'):
            ctx['con_open_tickets'] = Ticket.objects.filter(status='open').count()
            ctx['con_new_quotes'] = QuoteRequest.objects.filter(handled=False).count()
        return ctx
    cfg = getattr(request, 'platform_settings', None) or PlatformSettings.get()
    ctx = {'platform_cfg': cfg, 'sub_state': getattr(request, 'sub_state', None),
           'news_unread': Broadcast.objects.filter(workshops=ws).exclude(reads__user=user).count(),
           'support_answered': Ticket.objects.filter(workshop=ws, status='answered').count()}
    imp = request.session.get(IMPERSONATOR_KEY)
    if imp:
        ctx['impersonating'] = True
    ends = ws.subscription_ends
    if ends and ctx['sub_state'] in ('trial', 'active'):
        left = (ends - timezone.localdate()).days
        if left <= 7:
            ctx['sub_days_left'] = left
    if ctx['sub_state'] == 'grace' and ends:
        ctx['sub_lock_on'] = ends + timedelta(days=cfg.grace_days + 1)
    return ctx
