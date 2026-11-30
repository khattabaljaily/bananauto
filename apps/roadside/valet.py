"""Valet service: the customer asks for the car to be collected / delivered. The fee is the workshop's setting, shown on the
request page and copied onto the request, then charged as exactly that line on the work order (price shown = price charged)."""
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.decorators import STAFF, workshop_required
from apps.core.outbox import enqueue
from apps.core.templatetags.wa import wa_url
from apps.core.wamsg import valet_text
from apps.customers.models import Vehicle
from apps.core import customer_lang
from apps.core.customer_lang import customer_page
from apps.customers.lang import by_vehicle_token
from apps.workorders.models import WorkOrder, WorkOrderItem
from .forms import ValetForm
from .models import ValetRequest

MAX_OPEN = 2   # per car: stops a leaked link from flooding the front desk


def fee_label(kind):
    return _('رسوم استلام السيارة') if kind == 'pickup' else _('رسوم توصيل السيارة')


# ── public (customer, no login) ─────────────────────────────────────
@customer_page(by_vehicle_token)
def valet(request, token):
    v = get_object_or_404(Vehicle.objects.select_related('customer', 'workshop'), token=token)
    ws = v.workshop
    if not ws.is_active:
        return render(request, 'suspended.html', status=403)
    if not ws.valet_enabled:
        return render(request, 'roadside/valet_off.html', {'v': v, 'ws': ws})
    error = None
    form = ValetForm(request.POST or None, initial={'phone': v.customer.phone, 'kind': request.GET.get('kind', 'pickup')})
    if request.method == 'POST':
        if v.valet_requests.filter(status__in=('new', 'scheduled', 'on_way')).count() >= MAX_OPEN:
            error = _('لديك طلبات مفتوحة بالفعل. اتصل بنا لتعديلها.')
        elif form.is_valid():
            d = form.cleaned_data
            when = d['preferred_at']
            if timezone.is_naive(when):
                when = timezone.make_aware(when)
            if when < timezone.now() - timedelta(minutes=5):
                form.add_error('preferred_at', _('اختر موعداً قادماً.'))
            else:
                req = ValetRequest.objects.create(
                    workshop=ws, vehicle=v, kind=d['kind'], address=d['address'].strip(), lat=d['lat'], lng=d['lng'],
                    preferred_at=when, note=d['note'].strip(), contact_phone=(d['phone'] or v.customer.phone).strip(), fee=ws.valet_fee)
                return redirect('valet_status', token=v.token, req_token=req.token)
    return render(request, 'roadside/valet.html', {'v': v, 'ws': ws, 'form': form, 'error': error, 'fee': ws.valet_fee,
                                                   'kind': request.POST.get('kind') or request.GET.get('kind', 'pickup'),
                                                   'min_at': timezone.localtime().strftime('%Y-%m-%dT%H:%M')})


@customer_page(by_vehicle_token)
def valet_status(request, token, req_token):
    v = get_object_or_404(Vehicle.objects.select_related('workshop'), token=token)
    req = get_object_or_404(ValetRequest, token=req_token, vehicle=v)
    if request.method == 'POST' and request.POST.get('action') == 'cancel' and req.status in ('new', 'scheduled'):
        req.status = 'cancelled'
        req.save(update_fields=['status', 'updated_at'])
        return redirect('valet_status', token=token, req_token=req_token)
    return render(request, 'roadside/valet_status.html', {'v': v, 'ws': v.workshop, 'req': req})


# ── staff ───────────────────────────────────────────────────────────
@workshop_required(roles=STAFF)
def valet_list(request):
    items = list(ValetRequest.objects.filter(workshop=request.workshop).select_related('vehicle__customer', 'vehicle__plate_style')[:200])
    return render(request, 'roadside/valet_list.html', {'items': items, 'open_count': sum(1 for r in items if r.is_open)})


def _get(request, pk):
    return get_object_or_404(ValetRequest.objects.select_related('vehicle__customer', 'vehicle__plate_style', 'order'),
                             pk=pk, workshop=request.workshop)


@workshop_required(roles=STAFF)
def valet_detail(request, pk):
    r = _get(request, pk)
    ws = request.workshop
    phone = r.contact_phone or r.vehicle.customer.phone
    url = request.build_absolute_uri(f'/v/{r.vehicle.token}/valet/{r.token}/')
    when = timezone.localtime(r.preferred_at).strftime('%Y-%m-%d %H:%M')
    driver_msg = _('{kind}: {plate} ({car}). العنوان: {addr} {map}. الموعد: {when}. العميل: {name} {phone}').format(
        kind=r.get_kind_display(), plate=r.vehicle.plate, car=f'{r.vehicle.make} {r.vehicle.model}'.strip(), addr=r.address,
        map=r.maps_url, when=when, name=r.vehicle.customer.name, phone=phone)
    return render(request, 'roadside/valet_detail.html', {
        'r': r, 'phone': phone, 'statuses': ValetRequest.STATUSES, 'when_input': timezone.localtime(r.preferred_at).strftime('%Y-%m-%dT%H:%M'),
        'wa_driver': wa_url(r.driver_phone, driver_msg, ws.phone_country_code) if r.driver_phone else '',
        'wa_customer': wa_url(phone, valet_text('scheduled', r.kind, r.vehicle.plate, ws.name, when, r.driver_name, url,
                                             lang=customer_lang.of(r.vehicle.customer)), ws.phone_country_code),
        'fee_label': fee_label(r.kind)})


@workshop_required(roles=STAFF)
@require_POST
def valet_update(request, pk):
    r = _get(request, pk)
    ws = request.workshop
    new = request.POST.get('status') or r.status
    if new not in dict(ValetRequest.STATUSES):
        new = r.status
    r.driver_name = request.POST.get('driver_name', r.driver_name).strip()[:100]
    r.driver_phone = request.POST.get('driver_phone', r.driver_phone).strip()[:30]
    raw = request.POST.get('preferred_at', '')
    if raw:
        from datetime import datetime
        try:
            r.preferred_at = timezone.make_aware(datetime.strptime(raw, '%Y-%m-%dT%H:%M'))
        except ValueError:
            pass
    if new == 'on_way' and not r.driver_name:
        messages.error(request, _('اكتب اسم السائق قبل الإرسال.'))
        return redirect('roadside:valet_detail', pk=r.pk)
    changed = new != r.status
    r.status = new
    r.save()
    if changed:
        if new in ('scheduled', 'on_way', 'done'):
            url = request.build_absolute_uri(f'/v/{r.vehicle.token}/valet/{r.token}/')
            when = timezone.localtime(r.preferred_at).strftime('%Y-%m-%d %H:%M')
            enqueue(ws, r.contact_phone or r.vehicle.customer.phone,
                    valet_text(new, r.kind, r.vehicle.plate, ws.name, when, r.driver_name, url,
                               lang=customer_lang.of(r.vehicle.customer)), f'valet:{new}')
        audit(request, 'valet_status', f'Valet #{r.pk}', f'{r.vehicle.plate} → {new}')
    return redirect('roadside:valet_detail', pk=r.pk)


@workshop_required(roles=STAFF)
@require_POST
def valet_to_order(request, pk):
    """Open (pickup) or reuse (delivery) the car's work order and add the valet fee exactly as the customer saw it."""
    r = _get(request, pk)
    if r.order_id:
        return redirect('orders:detail', pk=r.order_id)
    label = r.get_kind_display()
    with transaction.atomic():
        order = None
        if r.kind == 'delivery':
            order = (WorkOrder.objects.filter(workshop=request.workshop, vehicle=r.vehicle)
                     .exclude(status__in=('delivered', 'cancelled')).order_by('-created_at').first())
        if order is None:
            parts = [f'[{label}] {r.address}']
            if r.note:
                parts.append(r.note)
            if r.maps_url:
                parts.append(r.maps_url)
            order = WorkOrder.objects.create(workshop=request.workshop, customer=r.vehicle.customer, vehicle=r.vehicle,
                                             complaint='\n'.join(parts))
        fee_added = False
        if r.fee > 0 and not hasattr(order, 'invoice'):
            WorkOrderItem.objects.create(order=order, kind='labor', description=str(fee_label(r.kind)), quantity=1, unit_price=r.fee,
                                         approval='approved')
            fee_added = True
        r.order = order
        r.save()
    if r.fee > 0 and not fee_added:
        messages.warning(request, _('الأمر مفوتر بالفعل، لم تُضف رسوم الخدمة. أضفها يدوياً إن لزم.'))
    audit(request, 'valet_order', f'Valet #{r.pk}', f'order #{order.number}')
    return redirect('orders:detail', pk=order.pk)
