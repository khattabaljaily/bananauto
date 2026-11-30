from datetime import timedelta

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
from apps.core.wamsg import sos_text
from apps.customers.models import Vehicle
from apps.core import customer_lang
from apps.core.customer_lang import customer_page
from apps.customers.lang import by_vehicle_token
from apps.workorders.models import WorkOrder
from .forms import SosForm
from .models import SYMPTOMS, RoadsideRequest
from .triage import triage

MAX_PER_HOUR = 3  # per car: stops a leaked link from flooding the front desk

# Where the customer's map opens before there is a GPS fix: the middle of the workshop's country (lat, lng, zoom).
MAP_CENTERS = {'Asia/Qatar': (25.2854, 51.5310, 10), 'Asia/Riyadh': (24.7136, 46.6753, 9), 'Asia/Dubai': (25.2048, 55.2708, 9),
               'Asia/Kuwait': (29.3759, 47.9774, 10), 'Asia/Bahrain': (26.2285, 50.5860, 11), 'Asia/Muscat': (23.5880, 58.3829, 10),
               'Africa/Cairo': (30.0444, 31.2357, 9), 'Africa/Khartoum': (15.5007, 32.5599, 9)}


def _pin(r):
    return {'lat': r.lat, 'lng': r.lng, 'acc': r.accuracy or 0} if r.has_location else None


def map_center(workshop):
    return list(MAP_CENTERS.get(workshop.timezone, MAP_CENTERS['Asia/Qatar']))


# ── public (customer, no login) ─────────────────────────────────────
@customer_page(by_vehicle_token)
def sos(request, token):
    v = get_object_or_404(Vehicle.objects.select_related('customer', 'workshop'), token=token)
    ws = v.workshop
    if not ws.is_active:
        return render(request, 'suspended.html', status=403)
    error = None
    form = SosForm(request.POST or None, initial={'phone': v.customer.phone})
    if request.method == 'POST':
        recent = v.roadside_requests.filter(created_at__gte=timezone.now() - timedelta(hours=1)).count()
        if recent >= MAX_PER_HOUR:
            error = _('أرسلت عدة طلبات خلال الساعة الأخيرة. اتصل بنا مباشرة على رقم الطوارئ.')
        elif form.is_valid():
            d = form.cleaned_data
            req = RoadsideRequest.objects.create(
                workshop=ws, vehicle=v, symptoms=d['symptoms'], note=d['note'].strip(), lat=d['lat'], lng=d['lng'],
                accuracy=d['accuracy'], location_manual=d['manual'], contact_phone=(d['phone'] or v.customer.phone).strip())
            return redirect('sos_status', token=v.token, req_token=req.token)
    return render(request, 'roadside/sos.html', {
        'v': v, 'ws': ws, 'form': form, 'symptoms': SYMPTOMS, 'error': error, 'map_center': map_center(ws),
        'emergency_phone': ws.emergency_phone or ws.phone})


@customer_page(by_vehicle_token)
def sos_status(request, token, req_token):
    v = get_object_or_404(Vehicle.objects.select_related('workshop'), token=token)
    req = get_object_or_404(RoadsideRequest, token=req_token, vehicle=v)
    if request.method == 'POST' and request.POST.get('action') == 'cancel' and req.status == 'new':
        req.status = 'cancelled'
        req.save(update_fields=['status', 'updated_at'])
        return redirect('sos_status', token=token, req_token=req_token)
    severity, advice = triage(req.symptoms)
    return render(request, 'roadside/status.html', {
        'v': v, 'ws': v.workshop, 'req': req, 'severity': severity, 'advice': advice, 'pin': _pin(req),
        'emergency_phone': v.workshop.emergency_phone or v.workshop.phone})


# ── staff ───────────────────────────────────────────────────────────
@workshop_required(roles=STAFF)
def roadside_list(request):
    items = list(RoadsideRequest.objects.filter(workshop=request.workshop).select_related('vehicle__customer', 'vehicle__plate_style'))
    colors = {'new': '#ff5a4d', 'dispatched': '#3b9bff', 'towed': '#2ee08a'}
    board = [{'lat': r.lat, 'lng': r.lng, 'plate': r.vehicle.plate, 'status': str(r.get_status_display()), 'color': colors[r.status],
              'url': reverse('roadside:detail', args=[r.pk]), 'label': str(_('فتح الطلب'))}
             for r in items if r.is_open and r.has_location]
    return render(request, 'roadside/list.html', {'items': items, 'open_count': sum(1 for r in items if r.is_open),
                                                  'board': board, 'map_center': map_center(request.workshop)})


@workshop_required(roles=STAFF)
def roadside_detail(request, pk):
    r = get_object_or_404(RoadsideRequest.objects.select_related('vehicle__customer', 'vehicle__plate_style', 'order'),
                          pk=pk, workshop=request.workshop)
    ws = request.workshop
    severity, advice = triage(r.symptoms)
    phone = r.contact_phone or r.vehicle.customer.phone
    status_url = request.build_absolute_uri(f'/v/{r.vehicle.token}/sos/{r.token}/')
    driver_msg = _('طلب سحب: {plate} ({car}). الموقع: {map}. العميل: {name} {phone}').format(
        plate=r.vehicle.plate, car=f'{r.vehicle.make} {r.vehicle.model}'.strip(), map=r.maps_url or _('غير محدد'),
        name=r.vehicle.customer.name, phone=phone)
    return render(request, 'roadside/detail.html', {
        'r': r, 'pin': _pin(r), 'severity': severity, 'advice': advice, 'phone': phone, 'statuses': RoadsideRequest.STATUSES,
        'wa_customer': wa_url(phone, sos_text('dispatched', r.vehicle.plate, ws.name, r.driver_name, status_url,
                                           lang=customer_lang.of(r.vehicle.customer)), ws.phone_country_code)
                       if r.driver_name else '',
        'wa_driver': wa_url(r.driver_phone, driver_msg, ws.phone_country_code) if r.driver_phone else ''})


@workshop_required(roles=STAFF)
@require_POST
def roadside_update(request, pk):
    """Assign a driver and/or move the request along. Moving to dispatched / towed / closed prepares the customer message."""
    r = get_object_or_404(RoadsideRequest.objects.select_related('vehicle__customer'), pk=pk, workshop=request.workshop)
    ws = request.workshop
    new = request.POST.get('status') or r.status
    if new not in dict(RoadsideRequest.STATUSES):
        new = r.status
    r.driver_name = request.POST.get('driver_name', r.driver_name).strip()[:100]
    r.driver_phone = request.POST.get('driver_phone', r.driver_phone).strip()[:30]
    if new == 'dispatched' and not r.driver_name:
        messages.error(request, _('اكتب اسم السائق قبل الإرسال.'))
        return redirect('roadside:detail', pk=r.pk)
    changed = new != r.status
    r.status = new
    r.save()
    if changed:
        if new in ('dispatched', 'towed', 'closed'):
            url = request.build_absolute_uri(f'/v/{r.vehicle.token}/sos/{r.token}/')
            enqueue(ws, r.contact_phone or r.vehicle.customer.phone,
                    sos_text(new, r.vehicle.plate, ws.name, r.driver_name, url,
                             lang=customer_lang.of(r.vehicle.customer)), f'sos:{new}')
        audit(request, 'roadside_status', f'SOS #{r.pk}', f'{r.vehicle.plate} → {new}')
    return redirect('roadside:detail', pk=r.pk)


@workshop_required(roles=STAFF)
@require_POST
def roadside_to_order(request, pk):
    """Pre-reception: open the work order from the SOS (complaint, location) so the car is ready to be checked on arrival."""
    r = get_object_or_404(RoadsideRequest.objects.select_related('vehicle__customer'), pk=pk, workshop=request.workshop)
    if r.order_id:
        return redirect('orders:detail', pk=r.order_id)
    parts = [_('[طوارئ] ') + '، '.join(str(s) for s in r.symptom_labels())] if r.symptoms else [_('[طوارئ] تعطل في الطريق')]
    if r.note:
        parts.append(r.note)
    if r.maps_url:
        parts.append(r.maps_url)
    with transaction.atomic():
        o = WorkOrder.objects.create(workshop=request.workshop, customer=r.vehicle.customer, vehicle=r.vehicle,
                                     complaint='\n'.join(parts))
        r.order = o
        if r.status == 'new':
            r.status = 'towed'
        r.save()
    audit(request, 'roadside_order', f'SOS #{r.pk}', f'order #{o.number}')
    return redirect('orders:detail', pk=o.pk)
