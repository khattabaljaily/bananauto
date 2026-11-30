from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import STAFF, workshop_required
from apps.core.models import PlateStyle
from apps.core.pagination import paginate
from apps.core.audit import log as audit
from apps.core.outbox import enqueue
from apps.core.wamsg import extra_text, status_text
from apps.customers.models import Customer, PackageUse, Vehicle
from apps.inventory.models import apply_stock_delta, move_stock, order_parts
from . import ai
from .forms import ExtraItemForm, ItemForm, PhotoForm, WorkOrderForm
from .models import AiRequest, Bay, Diagnosis, OrderPhoto, ServiceRating, WorkOrder, WorkOrderItem, pipeline_steps
from .views_extra import inspection_context
from .views_tech import back
from .warranty import active_warranties
from .zones import ZONE_LABELS, clean_zones

from .zones import ZONES as ZONES_LIST
from django.utils.translation import gettext as _


def _order(request, pk):
    return get_object_or_404(WorkOrder.objects.select_related('customer', 'vehicle'),
                             pk=pk, workshop=request.workshop)


@workshop_required
def order_list(request):
    status = request.GET.get('status', '')
    orders = WorkOrder.objects.filter(workshop=request.workshop).select_related('customer', 'vehicle')
    if status:
        orders = orders.filter(status=status)
    from django.db.models import Count
    counts = {r['status']: r['n'] for r in WorkOrder.objects.filter(workshop=request.workshop).values('status').annotate(n=Count('id'))}
    tabs = [(code, label, counts.get(code, 0)) for code, label in WorkOrder.STATUSES]
    page, pager = paginate(request, orders)
    return render(request, 'workorders/list.html', {
        'orders': page, 'pager': pager, 'status': status, 'statuses': WorkOrder.STATUSES, 'tabs': tabs,
        'total': sum(counts.values())})


@workshop_required(roles=STAFF)
def order_create(request):
    initial = {}
    vid = request.GET.get('vehicle')
    if vid:
        initial['vehicle'] = vid
    form = WorkOrderForm(request.POST or None, workshop=request.workshop, initial=initial)
    if request.method == 'POST' and form.is_valid():
        o = form.save(commit=False)
        o.workshop = request.workshop
        o.customer = o.vehicle.customer
        o.save()
        return redirect('orders:detail', pk=o.pk)
    return render(request, 'workorders/create.html', {'form': form, 'zones': ZONES_LIST})


@workshop_required
def order_detail(request, pk):
    o = _order(request, pk)
    track_url = request.build_absolute_uri(f'/t/{o.token}/')
    ctx = {'shop': o.workshop.name, 'plate': o.vehicle.plate, 'url': track_url}
    diagnosis = o.diagnoses.first()
    explain = o.ai_requests.filter(kind='explain').first()
    photos = list(o.photos.prefetch_related('analyses'))
    rank = {'high': 3, 'medium': 2, 'low': 1}
    heat = {}
    for c in (diagnosis.result.get('causes', []) if diagnosis else []):
        z = c.get('zone')
        if z in ZONE_LABELS and rank.get(c.get('likelihood'), 0) > rank.get(heat.get(z), 0):
            heat[z] = c['likelihood']
    return render(request, 'workorders/detail.html', {
        'order': o,
        'items': o.items.select_related('part'),
        'item_form': ItemForm(workshop=request.workshop),
        'photo_form': PhotoForm(),
        'statuses': WorkOrder.STATUSES,
        'steps': pipeline_steps(o.status),
        'invoice': getattr(o, 'invoice', None),
        'diagnosis': diagnosis,
        'heat': heat,
        'zone_chips': [(ZONE_LABELS[z], lv) for z, lv in sorted(heat.items(), key=lambda kv: -rank[kv[1]])],
        'selected_zones': [ZONE_LABELS[z] for z in o.zones if z in ZONE_LABELS],
        'explain': explain,
        'photos': photos,
        'ai_enabled': ai.is_enabled(), 'ai_vision': ai.vision_enabled(),
        'track_url': track_url,
        'wa_status_text': status_text(o.status, **ctx),
        'extra_form': ExtraItemForm(workshop=request.workshop, order=o),
        'pending_total': sum((i.total for i in o.items.all() if i.approval == 'pending'), Decimal('0')),
        'declined_total': sum((i.total for i in o.items.all() if i.approval == 'declined'), Decimal('0')),
        'can_extra': o.status in ('approved', 'in_progress', 'ready') and not hasattr(o, 'invoice'),
        'warranties': active_warranties(o.vehicle)[:6],
        'packages': [p for p in o.customer.packages.select_related('package') if p.is_valid],
        'rating': getattr(o, 'rating', None),
        'inspections': inspection_context(o),
        'order_notes': list(o.notes.select_related('user')),
        'sig_rows': [(st, lab, next((sg for sg in o.signatures.all() if sg.stage == st), None)) for st, lab in (('in', _('إقرار الاستلام')), ('out', _('إقرار التسليم')))],
        'claims': list(o.claims.all()),
    })


@workshop_required
@require_POST
def item_add(request, pk):
    o = _order(request, pk)
    if o.is_locked:
        messages.error(request, _('لا يمكن تعديل البنود بعد موافقة العميل.'))
        return redirect('orders:detail', pk=o.pk)
    form = ItemForm(request.POST, workshop=request.workshop)
    if form.is_valid():
        item = form.save(commit=False)
        item.order = o
        item.save()
        audit(request, 'item_add', f'#{o.number}', f'{item.description} × {item.quantity} @ {item.unit_price}')
        if item.part:
            from apps.inventory.models import reserved_map   # stock leaves at delivery, so approved orders already hold some
            free = item.part.quantity - reserved_map(request.workshop, exclude_order=o).get(item.part.pk, Decimal('0'))
            if item.quantity > free:
                messages.warning(request, _('تنبيه: المتوفر من «%(name)s» في المخزن %(q)s فقط.') % {
                    'name': item.part.name, 'q': max(free, Decimal('0')).normalize()})
    else:
        messages.error(request, _('بيانات البند غير صحيحة: ') + ' '.join(sum(form.errors.values(), [])))
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def item_delete(request, pk, item_pk):
    o = _order(request, pk)
    item = get_object_or_404(WorkOrderItem, pk=item_pk, order=o)
    if not o.is_locked or item.approval == 'pending':  # a pending extra can be withdrawn even on an approved order
        use = getattr(item, 'package_use', None)
        if use:  # giving the visit back to the customer's package
            use.purchase.remaining += 1
            use.purchase.save(update_fields=['remaining'])
        audit(request, 'item_delete', f'#{o.number}', f'{item.description} × {item.quantity} @ {item.unit_price}')
        item.delete()
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def extra_add(request, pk):
    """Extra work found during the repair: priced, optionally with a photo, and sent to the customer for approval."""
    o = _order(request, pk)
    if o.status not in ('approved', 'in_progress', 'ready') or hasattr(o, 'invoice'):
        messages.error(request, _('لا يمكن إضافة أعمال إضافية في هذه المرحلة.'))
        return redirect('orders:detail', pk=o.pk)
    form = ExtraItemForm(request.POST, workshop=request.workshop, order=o)
    if form.is_valid():
        item = form.save(commit=False)
        item.order, item.approval = o, 'pending'
        item.save()
        ws = o.workshop
        enqueue(ws, o.customer.phone, extra_text(o.vehicle.plate, ws.name, request.build_absolute_uri(f'/t/{o.token}/')), 'extra', order=o)
        audit(request, 'extra_add', f'#{o.number}', f'{item.description} @ {item.unit_price}')
        messages.success(request, _('أُرسل البند للعميل بانتظار موافقته (الرسالة جاهزة في صندوق الرسائل).'))
    else:
        messages.error(request, _('بيانات البند غير صحيحة: ') + ' '.join(sum(form.errors.values(), [])))
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def use_package(request, pk, purchase_pk):
    """Redeem one visit of the customer's prepaid package as a zero-price line on this order."""
    o = _order(request, pk)
    purchase = get_object_or_404(o.customer.packages.select_related('package'), pk=purchase_pk, workshop=request.workshop)
    if o.is_locked:
        messages.error(request, _('لا يمكن تعديل البنود بعد موافقة العميل.'))
    elif not purchase.is_valid:
        messages.error(request, _('الباقة منتهية أو مستهلكة.'))
    else:
        with transaction.atomic():
            item = WorkOrderItem.objects.create(order=o, kind='labor', description=f'{purchase.package.name} ({_("باقة")})',
                                                quantity=1, unit_price=0)
            PackageUse.objects.create(purchase=purchase, order=o, item=item)
            purchase.remaining -= 1
            purchase.save(update_fields=['remaining'])
        audit(request, 'package_use', f'#{o.number}', f'{purchase.package.name} → {purchase.remaining}')
        messages.success(request, _('تم استهلاك زيارة من الباقة.'))
    return redirect('orders:detail', pk=o.pk)


def _on_delivered(order):
    """Take the used parts out of stock (once) and schedule the vehicle's next service."""
    with transaction.atomic():
        if not order.stock_deducted:
            for item in order.items.filter(part__isnull=False, approval='approved').select_related('part'):
                move_stock(item.part, -item.quantity, 'order', order=order)
            order.stock_deducted = True
            order.save(update_fields=['stock_deducted'])
        ws, v = order.workshop, order.vehicle
        if order.odometer:
            v.next_service_km = order.odometer + ws.service_interval_km
        v.next_service_date = timezone.localdate() + timedelta(days=30 * ws.service_interval_months)
        v.save(update_fields=['next_service_km', 'next_service_date'])


def _on_cancelled(order, user=None):
    """A job cancelled after delivery: the parts it took go back on the shelf (like a customer return), so stock never
    shrinks for a sale that no longer exists. Delivering it again takes them again."""
    if not order.stock_deducted:
        return
    with transaction.atomic():
        apply_stock_delta(order, order_parts(order), {}, user=user, note=_('إلغاء الأمر #%(n)s') % {'n': order.number})
        order.stock_deducted = False
        order.save(update_fields=['stock_deducted'])


def _apply_status(o, new, request=None):
    """Change status with the floor side effects: job clock, bay, stock on delivery, timestamps, customer message, audit."""
    old = o.status
    o.status = new
    fields = ['status', 'updated_at']
    now = timezone.now()
    if new == 'in_progress' and not o.started_at:
        o.started_at = now
        fields.append('started_at')
    if new == 'ready' and not o.ready_at:
        o.ready_at = now
        fields.append('ready_at')
    if new == 'delivered':
        if not o.delivered_at:
            o.delivered_at = now
            fields.append('delivered_at')
        if not o.ready_at:
            o.ready_at = now
            fields.append('ready_at')
    if new in ('ready', 'delivered', 'cancelled') and o.bay_id:
        o.bay = None
        fields.append('bay')
    o.save(update_fields=fields)
    if new == 'delivered':
        _on_delivered(o)
    elif new == 'cancelled':
        _on_cancelled(o, request.user if request is not None else None)
    if new != old:
        ws = o.workshop
        url = f'/t/{o.token}/'
        if request is not None:
            url = request.build_absolute_uri(url)
        enqueue(ws, o.customer.phone, status_text(new, plate=o.vehicle.plate, shop=ws.name, url=url), f'status:{new}', order=o)
        if request is not None:
            audit(request, 'order_status', f'#{o.number}', f'{old} → {new}')


@workshop_required
@require_POST
def set_status(request, pk):
    o = _order(request, pk)
    new = request.POST.get('status')
    if new in dict(WorkOrder.STATUSES):
        _apply_status(o, new, request)
    return back(request, o)


def track(request, token):
    """Public page for the customer: status, quote, extra-work approvals, photos, rating. No login."""
    o = get_object_or_404(WorkOrder.objects.select_related('vehicle', 'workshop'), token=token)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'approve' and o.status == 'quoted':
            o.status = 'approved'
            o.save(update_fields=['status', 'updated_at'])
        elif action in ('approve_extra', 'decline_extra'):
            item = o.items.filter(pk=request.POST.get('item') or 0, approval='pending').first()
            if item and not hasattr(o, 'invoice'):
                item.approval = 'approved' if action == 'approve_extra' else 'declined'
                item.save(update_fields=['approval'])
        elif action == 'rate' and o.status == 'delivered' and not hasattr(o, 'rating'):
            try:
                stars = int(request.POST.get('stars', ''))
            except ValueError:
                stars = 0
            if 1 <= stars <= 5:
                ServiceRating.objects.create(workshop=o.workshop, order=o, stars=stars, comment=request.POST.get('comment', '')[:300])
        return redirect('track', token=token)
    items = list(o.items.all())
    return render(request, 'workorders/track.html', {
        'order': o, 'items': [i for i in items if i.approval == 'approved'],
        'extras': [i for i in items if i.approval == 'pending'], 'declined': [i for i in items if i.approval == 'declined'],
        'photos': o.photos.filter(public=True), 'rating': getattr(o, 'rating', None),
        'inspections': [i for i in inspection_context(o) if i['obj'].public], 'sigs': {sg.stage: sg for sg in o.signatures.all()},
        'steps': pipeline_steps(o.status)})


# ── AI features ─────────────────────────────────────────────────────
def _record(workshop, kind, order, result, usage, query='', photo=None):
    return AiRequest.objects.create(
        workshop=workshop, kind=kind, order=order, photo=photo, query=query[:300], result=result,
        provider=usage.provider, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)


@workshop_required
@require_POST
def diagnose(request, pk):
    o = _order(request, pk)
    try:
        ai.check_quota(request.workshop)
        result, usage = ai.diagnose(o)
    except ai.DiagnosisError as e:
        messages.error(request, str(e))
        return redirect('orders:detail', pk=o.pk)
    Diagnosis.objects.create(order=o, result=result, model=usage.model, provider=usage.provider,
                             input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def explain(request, pk):
    """Plain-language WhatsApp message for the customer, based on the latest diagnosis."""
    o = _order(request, pk)
    d = o.diagnoses.first()
    if not d:
        messages.error(request, _('شخّص العطل أولاً ثم اطلب الشرح للعميل.'))
        return redirect('orders:detail', pk=o.pk)
    try:
        ai.check_quota(request.workshop)
        text, usage = ai.explain_for_customer(o, d.result)
    except ai.DiagnosisError as e:
        messages.error(request, str(e))
        return redirect('orders:detail', pk=o.pk)
    _record(request.workshop, 'explain', o, {'text': text}, usage)
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def apply_suggestions(request, pk, diag_pk):
    """Add the ticked suggested lines to the quote, with prices the user typed."""
    o = _order(request, pk)
    if o.is_locked:
        messages.error(request, _('لا يمكن تعديل البنود بعد موافقة العميل.'))
        return redirect('orders:detail', pk=o.pk)
    d = get_object_or_404(Diagnosis, pk=diag_pk, order=o)
    suggested = d.result.get('suggested_items', [])
    added = 0
    for idx in request.POST.getlist('pick'):
        try:
            s = suggested[int(idx)]
            price = Decimal(request.POST.get(f'price_{idx}', '0') or '0')
        except (ValueError, IndexError, InvalidOperation):
            continue
        if price < 0:
            continue
        WorkOrderItem.objects.create(order=o, kind=s['kind'], description=s['description'][:300],
                                     quantity=Decimal(str(s['quantity'])), unit_price=price)
        added += 1
    messages.success(request, _('تمت إضافة %(n)s بند للعرض.') % {'n': added})
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def photo_add(request, pk):
    o = _order(request, pk)
    form = PhotoForm(request.POST, request.FILES)
    if form.is_valid():
        f = form.cleaned_data['image']
        if f.size > ai.MAX_IMAGE_BYTES:
            messages.error(request, _('الصورة كبيرة (الحد 5 ميجابايت).'))
        else:
            OrderPhoto.objects.create(order=o, image=f, note=form.cleaned_data['note'], stage=form.cleaned_data['stage'] or 'other',
                                      public=form.cleaned_data['public'])
    else:
        messages.error(request, _('ارفع صورة صحيحة.'))
    return back(request, o)


@workshop_required
@require_POST
def photo_toggle(request, pk, photo_pk):
    """Show / hide one photo on the customer's tracking page."""
    o = _order(request, pk)
    photo = get_object_or_404(OrderPhoto, pk=photo_pk, order=o)
    photo.public = not photo.public
    photo.save(update_fields=['public'])
    return redirect('orders:detail', pk=o.pk)


@workshop_required
@require_POST
def photo_analyze(request, pk, photo_pk):
    o = _order(request, pk)
    photo = get_object_or_404(OrderPhoto, pk=photo_pk, order=o)
    try:
        ai.check_quota(request.workshop)
        with photo.image.open('rb') as fh:
            data = fh.read()
        media_type = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp',
                      'gif': 'image/gif'}.get(photo.image.name.rsplit('.', 1)[-1].lower(), '')
        result, usage = ai.analyze_photo(o, data, media_type, photo.note)
    except ai.DiagnosisError as e:
        messages.error(request, str(e))
        return redirect('orders:detail', pk=o.pk)
    _record(request.workshop, 'photo', o, result, usage, query=photo.note, photo=photo)
    return redirect('orders:detail', pk=o.pk)


@workshop_required
def obd_lookup(request):
    result = None
    code = request.POST.get('code', '').strip().upper()[:10] if request.method == 'POST' else ''
    vehicles = Vehicle.objects.filter(workshop=request.workshop).select_related('customer')
    if request.method == 'POST' and code:
        vehicle = vehicles.filter(pk=request.POST.get('vehicle') or 0).first()
        try:
            ai.check_quota(request.workshop)
            result, usage = ai.lookup_obd(code, vehicle)
            _record(request.workshop, 'obd', None, result, usage, query=code)
        except ai.DiagnosisError as e:
            messages.error(request, str(e))
    return render(request, 'workorders/obd.html', {
        'result': result, 'code': code, 'vehicles': vehicles, 'ai_enabled': ai.is_enabled()})


@workshop_required
@require_POST
def save_zones(request, pk):
    o = _order(request, pk)
    o.zones = clean_zones(request.POST.get('zones', ''))
    o.save(update_fields=['zones', 'updated_at'])
    messages.success(request, _('تم حفظ مناطق العطل.'))
    return redirect('orders:detail', pk=o.pk)


# ── Reception in 30 seconds ─────────────────────────────────────────
def _norm_plate(raw):
    return ''.join(ch for ch in (raw or '').upper() if ch.isalnum())[:20]


def _vehicle_by_plate(workshop, plate):
    return (Vehicle.objects.filter(workshop=workshop, plate__iexact=plate).select_related('customer').first()
            if plate else None)


def _vehicle_json(v):
    last = v.orders.order_by('-created_at').first()
    return {'found': True, 'make': v.make, 'model': v.model, 'year': v.year or '',
            'customer_name': v.customer.name, 'customer_phone': v.customer.phone,
            'last_visit': f'{last.created_at:%Y-%m-%d}' if last else '', 'last_odometer': last.odometer if last else ''}


@workshop_required(roles=STAFF)
def quick_lookup(request):
    v = _vehicle_by_plate(request.workshop, _norm_plate(request.GET.get('plate')))
    return JsonResponse(_vehicle_json(v) if v else {'found': False})


@workshop_required(roles=STAFF)
@require_POST
def quick_plate(request):
    """Photo of the plate/car -> plate number + make/model (Claude vision), plus the existing customer if known."""
    f = request.FILES.get('image')
    if not f:
        return JsonResponse({'error': _('لم تصل صورة.')}, status=400)
    try:
        ai.check_quota(request.workshop)
        result, usage = ai.identify_plate(f.read(), f.content_type)
    except ai.DiagnosisError as e:
        return JsonResponse({'error': str(e)}, status=400)
    _record(request.workshop, 'plate', None, result, usage)
    plate = _norm_plate(result.get('plate'))
    v = _vehicle_by_plate(request.workshop, plate)
    out = {'plate': plate, 'type': result.get('type', ''), 'make': result.get('make', ''), 'model': result.get('model', ''),
           'confidence': result.get('confidence'), 'notes': result.get('notes', ''), 'existing': _vehicle_json(v) if v else None}
    return JsonResponse(out)


@workshop_required(roles=STAFF)
def quick_reception(request):
    if request.method == 'POST':
        p = request.POST
        plate = _norm_plate(p.get('plate'))
        complaint = p.get('complaint', '').strip()
        vehicle = _vehicle_by_plate(request.workshop, plate)
        error = None
        if not plate:
            error = _('اكتب رقم اللوحة أو صوّرها.')
        elif not complaint:
            error = _('اكتب شكوى العميل (يمكنك الإملاء بالصوت).')
        elif not vehicle and not (p.get('customer_name', '').strip() and p.get('customer_phone', '').strip()):
            error = _('سيارة جديدة: أدخل اسم العميل وهاتفه.')
        if error:
            messages.error(request, error)
            return render(request, 'workorders/quick.html', {'post': p, 'ai_enabled': ai.is_enabled(), 'ai_vision': ai.vision_enabled(), 'plate_styles': PlateStyle.objects.filter(is_active=True)})
        with transaction.atomic():
            if not vehicle:
                phone = p['customer_phone'].strip()
                customer = (Customer.objects.filter(workshop=request.workshop, phone=phone).first()
                            or Customer.objects.create(workshop=request.workshop, name=p['customer_name'].strip(), phone=phone))
                try:
                    year = int(p.get('year') or 0) or None
                except ValueError:
                    year = None
                vehicle = Vehicle.objects.create(workshop=request.workshop, customer=customer, plate=plate, plate_style=PlateStyle.objects.filter(pk=p.get('plate_style') or 0, is_active=True).first(),
                                                 make=p.get('make', '').strip()[:50], model=p.get('model', '').strip()[:50], year=year)
            try:
                odo = int(p.get('odometer') or 0) or None
            except ValueError:
                odo = None
            order = WorkOrder.objects.create(workshop=request.workshop, customer=vehicle.customer, vehicle=vehicle,
                                             odometer=odo, complaint=complaint, zones=clean_zones(p.get('zones', '')))
        if p.get('diagnose') and ai.is_enabled():
            try:
                ai.check_quota(request.workshop)
                result, usage = ai.diagnose(order)
                Diagnosis.objects.create(order=order, result=result, model=usage.model, provider=usage.provider,
                                         input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
            except ai.DiagnosisError as e:
                messages.error(request, _('تم فتح الأمر، لكن التشخيص تعذّر: %(e)s') % {'e': e})
        return redirect('orders:detail', pk=order.pk)
    return render(request, 'workorders/quick.html', {'post': {}, 'ai_enabled': ai.is_enabled(), 'ai_vision': ai.vision_enabled(), 'plate_styles': PlateStyle.objects.filter(is_active=True)})


# ── Live bay board ──────────────────────────────────────────────────
@workshop_required
def bays_board(request):
    ws = request.workshop
    bays = list(Bay.objects.filter(workshop=ws))
    on_floor = (WorkOrder.objects.filter(workshop=ws).exclude(status__in=('delivered', 'cancelled'))
                .select_related('vehicle', 'customer', 'technician'))
    by_bay = {o.bay_id: o for o in on_floor if o.bay_id}
    queue = [o for o in on_floor if not o.bay_id and o.status != 'ready']
    ready = [o for o in on_floor if not o.bay_id and o.status == 'ready']
    now = timezone.now()
    for b in bays:
        o = by_bay.get(b.id)
        b.order = o
        if o and o.started_at and o.estimated_minutes:
            used = (now - o.started_at).total_seconds() / 60
            o.pct = int(min(100, used * 100 / o.estimated_minutes))
            o.level = 'late' if used > o.estimated_minutes else 'warn' if used > o.estimated_minutes * .8 else 'ok'
    return render(request, 'workorders/bays.html', {'bays': bays, 'queue': queue, 'ready': ready, 'bays_free': sum(1 for b in bays if not b.order)})


@workshop_required(roles=STAFF)
@require_POST
def bay_create(request):
    name = request.POST.get('name', '').strip()[:60]
    if name:
        n = Bay.objects.filter(workshop=request.workshop).count()
        Bay.objects.create(workshop=request.workshop, name=name, position=n)
    return redirect('orders:bays')


@workshop_required(roles=STAFF)
@require_POST
def bay_delete(request, pk):
    bay = get_object_or_404(Bay, pk=pk, workshop=request.workshop)
    if bay.orders.exclude(status__in=('delivered', 'cancelled')).exists():
        messages.error(request, _('المنصة مشغولة، أخلِها أولاً.'))
    else:
        bay.delete()
    return redirect('orders:bays')


@workshop_required(roles=STAFF)
@require_POST
def bay_assign(request):
    """Put a car on a bay (or take it off with an empty bay). One car per bay; starting work starts the clock."""
    o = get_object_or_404(WorkOrder, pk=request.POST.get('order') or 0, workshop=request.workshop)
    bay_id = request.POST.get('bay')
    ajax = request.headers.get('x-requested-with') == 'fetch'
    def done(ok, msg=''):
        if ajax:
            return JsonResponse({'ok': ok, 'error': msg}, status=200 if ok else 409)
        if msg:
            messages.error(request, msg)
        return redirect('orders:bays')
    if not bay_id:
        o.bay = None
        o.save(update_fields=['bay', 'updated_at'])
        return done(True)
    bay = get_object_or_404(Bay, pk=bay_id, workshop=request.workshop)
    if bay.orders.exclude(pk=o.pk).exclude(status__in=('delivered', 'cancelled')).exists():
        return done(False, _('المنصة مشغولة بسيارة أخرى.'))
    if o.status in ('delivered', 'cancelled'):
        return done(False, _('لا يمكن وضع أمر منتهٍ على منصة.'))
    o.bay = bay
    o.save(update_fields=['bay', 'updated_at'])
    if o.status == 'approved':          # approved car on the lift -> work starts, clock starts
        _apply_status(o, 'in_progress')
    elif o.status == 'in_progress' and not o.started_at:
        o.started_at = timezone.now()
        o.save(update_fields=['started_at'])
    return done(True)


@workshop_required(roles=STAFF)
@require_POST
def order_estimate(request, pk):
    o = _order(request, pk)
    try:
        m = int(request.POST.get('minutes') or 0)
    except ValueError:
        m = 0
    o.estimated_minutes = m if 0 < m <= 60 * 24 else None
    o.save(update_fields=['estimated_minutes', 'updated_at'])
    return redirect('orders:bays')
