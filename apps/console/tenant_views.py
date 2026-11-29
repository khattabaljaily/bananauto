"""The workshop's side of the platform: its subscription, support tickets with Banan, platform notices, and the public
"request a quote" page."""
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.decorators import OWNER, workshop_required
from .forms import QuoteForm, ReplyForm, TicketForm
from .models import Broadcast, BroadcastRead, PlatformSettings, SubscriptionPayment, Ticket, TicketMessage
from . import services


def _subscription_ctx(request):
    ws = request.workshop
    return {'ws': ws, 'state': request.sub_state or services.state(ws), 'states': services.STATES,
            'lock_on': services.lock_date(ws), 'cfg': PlatformSettings.get()}


def subscription(request):
    """Open even when the subscription is locked (the middleware sends locked workshops here)."""
    if not request.user.is_authenticated:
        return redirect('login')
    if request.workshop is None:
        return redirect('platform:home' if request.user.is_platform_staff else 'login')
    ctx = _subscription_ctx(request)
    if request.user.role == 'owner':
        ctx['payments'] = SubscriptionPayment.objects.filter(workshop=request.workshop)
    return render(request, 'console/subscription.html', ctx)


@workshop_required(roles=OWNER)
def my_receipt(request, pk):
    p = get_object_or_404(SubscriptionPayment.objects.select_related('workshop'), pk=pk, workshop=request.workshop)
    return render(request, 'console/receipt.html', {'p': p, 'console': False})


# ── support tickets ──────────────────────────────────────────────────
def _support_user(request):
    """Tickets stay reachable when the subscription is locked, so this does not use workshop_required's checks beyond
    being a signed-in workshop user."""
    return request.user.is_authenticated and request.workshop is not None


def support(request):
    if not _support_user(request):
        return redirect('login')
    items = Ticket.objects.filter(workshop=request.workshop).annotate(n=Count('messages'))
    return render(request, 'console/support.html', {'items': items})


def support_new(request):
    if not _support_user(request):
        return redirect('login')
    form = TicketForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        t = Ticket.objects.create(workshop=request.workshop, subject=d['subject'], created_by=request.user)
        TicketMessage.objects.create(ticket=t, author=request.user, body=d['body'], image=d.get('image') or '')
        audit(request, 'ticket_new', f'#{t.pk}', d['subject'])
        messages.success(request, _('وصلت تذكرتك إلى فريق بنان، وسيظهر الرد هنا.'))
        return redirect('support_ticket', pk=t.pk)
    return render(request, 'console/support_new.html', {'form': form})


def support_ticket(request, pk):
    if not _support_user(request):
        return redirect('login')
    t = get_object_or_404(Ticket, pk=pk, workshop=request.workshop)
    form = ReplyForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        m = form.save(commit=False)
        m.ticket, m.author, m.from_platform = t, request.user, False
        m.save()
        t.status = 'open'     # a reply from the workshop (re)opens it for the platform
        t.save(update_fields=['status', 'updated_at'])
        messages.success(request, _('أُرسلت رسالتك.'))
        return redirect('support_ticket', pk=t.pk)
    return render(request, 'console/support_ticket.html', {'t': t, 'msgs': t.messages.select_related('author'), 'form': form})


@require_POST
def support_close(request, pk):
    if not _support_user(request):
        return redirect('login')
    t = get_object_or_404(Ticket, pk=pk, workshop=request.workshop)
    t.status = 'closed'
    t.save(update_fields=['status', 'updated_at'])
    return redirect('support_ticket', pk=t.pk)


# ── platform notices ─────────────────────────────────────────────────
def news(request):
    if not _support_user(request):
        return redirect('login')
    items = list(Broadcast.objects.filter(workshops=request.workshop)[:100])
    seen = set(BroadcastRead.objects.filter(user=request.user, broadcast__in=items).values_list('broadcast_id', flat=True))
    for b in items:
        b.unread = b.pk not in seen
    BroadcastRead.objects.bulk_create([BroadcastRead(broadcast=b, user=request.user) for b in items if b.unread], ignore_conflicts=True)
    return render(request, 'console/news.html', {'items': items})


# ── public: request a quote ──────────────────────────────────────────
def quote(request):
    form = QuoteForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if not form.cleaned_data.get('website'):
            form.save()
        return render(request, 'console/quote.html', {'sent': True, 'cfg': PlatformSettings.get()})
    return render(request, 'console/quote.html', {'form': form, 'cfg': PlatformSettings.get()})
