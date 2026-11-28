"""Platform console — for the platform owner only (superuser). Tenants never see these pages."""
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.workorders import ai
from apps.workorders.models import AiRequest, Diagnosis, WorkOrder
from .decorators import platform_required
from .models import Workshop
from django.utils.translation import gettext as _


def _month_start():
    return timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _ai_cost(workshop=None):
    """(calls, estimated USD) for the current month, optionally for one workshop."""
    start = _month_start()
    d = Diagnosis.objects.filter(created_at__gte=start)
    a = AiRequest.objects.filter(created_at__gte=start)
    if workshop:
        d, a = d.filter(order__workshop=workshop), a.filter(workshop=workshop)
    tin = (d.aggregate(s=Sum('input_tokens'))['s'] or 0) + (a.aggregate(s=Sum('input_tokens'))['s'] or 0)
    tout = (d.aggregate(s=Sum('output_tokens'))['s'] or 0) + (a.aggregate(s=Sum('output_tokens'))['s'] or 0)
    pin, pout = settings.AI_PRICE_PER_MTOK
    return d.count() + a.count(), round(tin * pin / 1e6 + tout * pout / 1e6, 2)


def _rows():
    start = _month_start()
    rows = []
    for w in Workshop.objects.annotate(n_users=Count('users', distinct=True)).order_by('-created_at'):
        orders = WorkOrder.objects.filter(workshop=w)
        w.n_orders = orders.count()
        w.n_orders_month = orders.filter(created_at__gte=start).count()
        owner = User.objects.filter(workshop=w, role='owner').order_by('id').first()
        rows.append({'w': w, 'owner': owner, 'ai_used': ai.used_this_month(w)})
    return rows


@platform_required
def home(request):
    rows = _rows()
    today = timezone.localdate()
    calls, cost = _ai_cost()
    return render(request, 'platform/home.html', {
        'rows': rows, 'today': today,
        'total': len(rows), 'active': sum(1 for r in rows if r['w'].is_active),
        'ending': sum(1 for r in rows if r['w'].subscription_ends and today <= r['w'].subscription_ends <= today + timedelta(days=7)),
        'orders_month': sum(r['w'].n_orders_month for r in rows), 'ai_calls': calls, 'ai_cost': cost})


class PlatformWorkshopForm(forms.ModelForm):
    class Meta:
        model = Workshop
        fields = ('plan', 'subscription_ends', 'ai_monthly_limit', 'is_active', 'notes')
        widgets = {'subscription_ends': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'notes': forms.Textarea(attrs={'rows': 3})}


@platform_required
def workshop_detail(request, pk):
    w = get_object_or_404(Workshop, pk=pk)
    form = PlatformWorkshopForm(request.POST or None, instance=w)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('تم حفظ بيانات الورشة.'))
        return redirect('platform:workshop', pk=w.pk)
    calls, cost = _ai_cost(w)
    return render(request, 'platform/workshop.html', {
        'w': w, 'form': form, 'users': User.objects.filter(workshop=w).order_by('role', 'id'),
        'n_orders': WorkOrder.objects.filter(workshop=w).count(), 'ai_calls': calls, 'ai_cost': cost,
        'ai_used': ai.used_this_month(w)})


@platform_required
@require_POST
def workshop_toggle(request, pk):
    w = get_object_or_404(Workshop, pk=pk)
    w.is_active = not w.is_active
    w.save(update_fields=['is_active'])
    return redirect(request.POST.get('next') or 'platform:home')


@platform_required
@require_POST
def workshop_extend(request, pk):
    w = get_object_or_404(Workshop, pk=pk)
    base = max(w.subscription_ends or timezone.localdate(), timezone.localdate())
    w.subscription_ends = base + timedelta(days=30)
    w.save(update_fields=['subscription_ends'])
    messages.success(request, _('تم التمديد حتى %(d)s.') % {'d': w.subscription_ends})
    return redirect(request.POST.get('next') or 'platform:home')


# ── Licence plate looks ─────────────────────────────────────────────
from .models import PlateStyle  # noqa: E402


class PlateStyleForm(forms.ModelForm):
    class Meta:
        model = PlateStyle
        exclude = ('position',)
        widgets = {f: forms.TextInput(attrs={'type': 'color'}) for f in ('bg_color', 'text_color', 'border_color', 'band_color')}


@platform_required
def plates(request):
    return render(request, 'platform/plates.html', {'styles': PlateStyle.objects.all()})


@platform_required
def plate_edit(request, pk=None):
    style = get_object_or_404(PlateStyle, pk=pk) if pk else None
    form = PlateStyleForm(request.POST or None, request.FILES or None, instance=style)
    if request.method == 'POST' and form.is_valid():
        s = form.save(commit=False)
        if not style:
            s.position = (PlateStyle.objects.aggregate(m=Sum('position'))['m'] or 0) + 1
        s.save()
        messages.success(request, _('تم حفظ شكل اللوحة.'))
        return redirect('platform:plates')
    return render(request, 'platform/plate_form.html', {'form': form, 'style': form.instance, 'is_new': style is None})


@platform_required
@require_POST
def plate_preview(request):
    """Live preview fragment: renders the posted (unsaved) values."""
    form = PlateStyleForm(request.POST, instance=PlateStyle())
    form.is_valid()
    return render(request, 'platform/_plate_preview.html', {'style': form.instance})


@platform_required
@require_POST
def plate_toggle(request, pk):
    s = get_object_or_404(PlateStyle, pk=pk)
    s.is_active = not s.is_active
    s.save(update_fields=['is_active'])
    return redirect('platform:plates')
