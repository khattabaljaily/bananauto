from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.perms import has, require
from apps.core.decorators import workshop_required
from apps.core.models import PlateStyle
from apps.core.pagination import paginate
from apps.core.audit import log as audit
from apps.core.outbox import enqueue
from apps.core.wamsg import extra_text, status_text
from apps.core import alerts, customer_lang
from apps.core.customer_lang import customer_page
from apps.customers import matching
from apps.customers.models import Customer, PackageUse, Vehicle
from apps.inventory.models import Part, apply_stock_delta, move_stock, order_parts
from . import flow, ai
from .views_tech import NEXT_STEP, team_context, technicians
from .models import OrderNote
from apps.core.models import ActivityLog
from apps.core.numbers import number, whole
from apps.core.text import fold
from apps.core.guard import lock_workshop, no_write_lock
from .forms import ExtraItemForm, ItemForm, PhotoForm, WorkOrderForm
from .models import AiRequest, Bay, Diagnosis, OrderPhoto, ServiceRating, WorkOrder, WorkOrderItem, pipeline_steps
from .inspection import POINTS
from .views_extra import inspection_context
from .views_tech import back
from .warranty import active_warranties
from .zones import ZONE_LABELS, clean_zones

from .zones import ZONES as ZONES_LIST
from django.utils.translation import gettext as _
from apps.core.templatetags.money import money


def _order(request, pk):
    """The order within this workshop; a technician only reaches the orders assigned to them."""
    qs = WorkOrder.objects.select_related('customer', 'vehicle').filter(workshop=request.workshop)
    if request.user.role == 'technician':
        qs = qs.filter(assignments__user=request.user)
    return get_object_or_404(qs, pk=pk)


@workshop_required
def order_list(request):
    status = request.GET.get('status', '')
    orders = WorkOrder.objects.filter(workshop=request.workshop, **({'assignments__user': request.user} if request.user.role == 'technician' else {})).select_related('customer', 'vehicle')
    if status:
        orders = orders.filter(status=status)
    q = request.GET.get('q', '').strip()[:80]
    if q:
        found = Q(vehicle__plate__icontains=q)
        if request.user.role != 'technician':   # a technician never sees phones, so cannot probe them either
            found |= Q(customer__name__icontains=q) | Q(customer__phone__icontains=q)
        number_part = whole(q.lstrip('#'))
        if number_part:
            found |= Q(number=number_part)
        orders = orders.filter(found)
    from django.db.models import Count
    counts = {r['status']: r['n'] for r in WorkOrder.objects.filter(workshop=request.workshop, **({'assignments__user': request.user} if request.user.role == 'technician' else {})).values('status').annotate(n=Count('id'))}
    tabs = [(code, label, counts.get(code, 0)) for code, label in WorkOrder.STATUSES]
    page, pager = paginate(request, orders)
    return render(request, 'workorders/list.html', {
        'orders': page, 'pager': pager, 'status': status, 'statuses': WorkOrder.STATUSES, 'tabs': tabs,
        'total': sum(counts.values()), 'q': q})


@workshop_required
def order_create(request):
    initial = {}
    vid = request.GET.get('vehicle')
    if vid:
        initial['vehicle'] = vid
    form = WorkOrderForm(request.POST or None, workshop=request.workshop, initial=initial,
                         can_assign=has(request.user, 'orders.assign'))
    if request.method == 'POST' and form.is_valid():
        o = form.save(commit=False)
        o.workshop = request.workshop
        o.customer = o.vehicle.customer
        o.save()
        form.save_team(o)
        return redirect('orders:detail', pk=o.pk)
    return render(request, 'workorders/create.html', {'form': form, 'zones': ZONES_LIST})


def _with_quoted(order, inspections):
    """Each flagged point of an inspection, with the quote line already made from it (or None)."""
    items = list(order.items.all())
    for i in inspections:
        i['rows'] = [(code, label, level, next((x for x in items if _quotes_finding(x, code)), None))
                     for code, label, level in i['findings']]
    return inspections


@workshop_required
def order_detail(request, pk):
    o = _order(request, pk)
    alerts.seen_order(request.user, o)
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
    if request.user.role == 'technician':   # execution only: no prices, no phone, no quote
        return render(request, 'workorders/detail_tech.html', {
            'order': o, 'moves': flow.allowed(o, request.user), 'next_step': NEXT_STEP.get(o.status), 'photos': photos,
            'photo_form': PhotoForm(), 'order_notes': o.notes.select_related('user'), 'inspections': inspection_context(o),
            **team_context(o, request.user), 'my_items': o.items.filter(technician=request.user, approval='approved'),
            'selected_zones': [ZONE_LABELS[z] for z in o.zones if z in ZONE_LABELS]})
    team = list(o.assignments.select_related('user'))
    shares = o.labor_shares()
    for a in team:
        a.labor = shares.get(a.user_id, Decimal('0'))
    on_team = {a.user_id for a in team}
    items = list(o.items.select_related('part', 'technician'))
    return render(request, 'workorders/detail.html', {
        'order': o,
        'team': team,
        'team_open': o.status not in ('delivered', 'cancelled'),
        'deletable': sum(1 for i in items if not o.is_locked or i.approval == 'pending'),
        'suggestions': _suggestions(o, diagnosis),
        'open_diagnosis': bool(diagnosis) and request.GET.get('diag') == '1',
        'moves': flow.allowed(o, request.user),
        'cancel_needs_reason': bool(getattr(o, 'invoice', None) or o.delivered_at),
        'technicians': technicians(request.workshop).exclude(pk__in=on_team),
        'any_technicians': bool(on_team) or technicians(request.workshop).exists(),
        'items': items,
        'item_form': ItemForm(workshop=request.workshop, priced=has(request.user, 'orders.item_price')),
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
        'wa_status_text': status_text(o.status, lang=customer_lang.of(o.customer), **ctx),
        'extra_form': ExtraItemForm(workshop=request.workshop, order=o, priced=has(request.user, 'orders.item_price')),
        'pending_total': sum((i.total for i in o.items.all() if i.approval == 'pending'), Decimal('0')),
        'declined_total': sum((i.total for i in o.items.all() if i.approval == 'declined'), Decimal('0')),
        'can_extra': o.status in ('approved', 'in_progress', 'ready') and not hasattr(o, 'invoice'),
        'warranties': active_warranties(o.vehicle)[:6],
        'packages': [p for p in o.customer.packages.select_related('package') if p.is_valid],
        'rating': getattr(o, 'rating', None),
        'inspections': _with_quoted(o, inspection_context(o)),
        'order_notes': list(o.notes.select_related('user')),
        'sig_rows': [(st, lab, next((sg for sg in o.signatures.all() if sg.stage == st), None)) for st, lab in (('in', _('إقرار الاستلام')), ('out', _('إقرار التسليم')))],
        'claims': list(o.claims.all()),
    })


def _finding(request, order):
    """(inspection point code sent with the form or '', True when that fault is already on the quote)."""
    code = request.POST.get('finding', '')
    if code not in POINTS:
        return '', False
    return code, any(_quotes_finding(i, code) for i in order.items.all())


def _quotes_finding(item, code):
    # lines quoted before the code was stored carry the point's name as their text
    return item.finding == code or (not item.finding and item.description == str(POINTS[code]))


def _back_to_order(request, order):
    """After quoting a fault from the inspection list, stay at that list."""
    url = reverse('orders:detail', args=[order.pk])
    return redirect(url + '#checks' if request.POST.get('finding') in POINTS else url)


@workshop_required
@require_POST
def item_add(request, pk):
    o = _order(request, pk)
    if o.is_locked:
        messages.error(request, _('لا يمكن تعديل البنود بعد موافقة العميل.'))
        return redirect('orders:detail', pk=o.pk)
    code, quoted = _finding(request, o)
    if quoted:
        messages.info(request, _('هذا العطل مضاف للعرض من قبل.'))
        return _back_to_order(request, o)
    form = ItemForm(request.POST, workshop=request.workshop, priced=has(request.user, 'orders.item_price'))
    if form.is_valid():
        item = form.save(commit=False)
        item.order, item.finding = o, code
        item.save()
        if code:
            messages.success(request, _('أُضيف «%(d)s» إلى بنود العرض.') % {'d': item.description})
        audit(request, 'item_add', f'#{o.number}', f'{item.description} × {item.quantity} @ {item.unit_price}')
        if item.part:
            from apps.inventory.models import reserved_map   # stock leaves at delivery, so approved orders already hold some
            free = item.part.quantity - reserved_map(request.workshop, exclude_order=o).get(item.part.pk, Decimal('0'))
            if item.quantity > free:
                messages.warning(request, _('تنبيه: المتوفر من «%(name)s» في المخزن %(q)s فقط.') % {
                    'name': item.part.name, 'q': max(free, Decimal('0')).normalize()})
    else:
        messages.error(request, _('بيانات البند غير صحيحة: ') + ' '.join(sum(form.errors.values(), [])))
    return _back_to_order(request, o)


@workshop_required
@require_POST
def item_delete(request, pk, item_pk):
    o = _order(request, pk)
    item = get_object_or_404(WorkOrderItem, pk=item_pk, order=o)
    if not o.is_locked or item.approval == 'pending':  # a pending extra can be withdrawn even on an approved order
        _delete_item(request, o, item)
    return redirect('orders:detail', pk=o.pk)


def _delete_item(request, order, item):
    use = getattr(item, 'package_use', None)
    if use:  # giving the visit back to the customer's package
        use.purchase.refresh_from_db(fields=['remaining'])
        use.purchase.remaining += 1
        use.purchase.save(update_fields=['remaining'])
    audit(request, 'item_delete', f'#{order.number}', f'{item.description} × {item.quantity} @ {item.unit_price}')
    item.delete()


@workshop_required
@require_POST
def items_delete(request, pk):
    """Delete the ticked quote lines in one go, under the same rule as deleting one line."""
    o = _order(request, pk)
    ids = [n for n in (whole(x) for x in request.POST.getlist('item')) if n]
    locked = o.is_locked
    rows = [i for i in o.items.filter(pk__in=ids) if not locked or i.approval == 'pending']
    for item in rows:
        _delete_item(request, o, item)
    if rows:
        messages.success(request, _('حُذف %(n)s بند.') % {'n': len(rows)})
    else:
        messages.error(request, _('حدد البنود المطلوب حذفها.'))
    return redirect(reverse('orders:detail', args=[o.pk]) + '#quote')


@workshop_required
@require_POST
def item_technician(request, pk, item_pk):
    """Who did one labour line (it decides whose commission that labour is)."""
    o = _order(request, pk)
    item = get_object_or_404(WorkOrderItem, pk=item_pk, order=o, kind='labor')
    raw = request.POST.get('technician', '')
    row = o.assignments.select_related('user').filter(user_id=whole(raw) or 0).first()
    if o.status in ('delivered', 'cancelled') or (raw and not row):
        messages.error(request, _('لا يمكن تغيير الفني لهذا الأمر.'))
    else:
        item.technician = row.user if row else None
        item.save(update_fields=['technician'])
        audit(request, 'order_assign', f'#{o.number}', f'{item.description} → {row.user.display_name() if row else "—"}')
    return redirect(reverse('orders:detail', args=[o.pk]) + '#quote')


@workshop_required
@require_POST
def extra_add(request, pk):
    """Extra work found during the repair: priced, optionally with a photo, and sent to the customer for approval."""
    o = _order(request, pk)
    if o.status not in ('approved', 'in_progress', 'ready') or hasattr(o, 'invoice'):
        messages.error(request, _('لا يمكن إضافة أعمال إضافية في هذه المرحلة.'))
        return redirect('orders:detail', pk=o.pk)
    code, quoted = _finding(request, o)
    if quoted:
        messages.info(request, _('هذا العطل مضاف للعرض من قبل.'))
        return _back_to_order(request, o)
    form = ExtraItemForm(request.POST, workshop=request.workshop, order=o, priced=has(request.user, 'orders.item_price'))
    if form.is_valid():
        item = form.save(commit=False)
        item.order, item.approval, item.finding = o, 'pending', code
        item.save()
        ws = o.workshop
        enqueue(ws, o.customer.phone, extra_text(o.vehicle.plate, ws.name, request.build_absolute_uri(f'/t/{o.token}/'),
                                                      lang=customer_lang.of(o.customer)), 'extra', order=o)
        audit(request, 'extra_add', f'#{o.number}', f'{item.description} @ {item.unit_price}')
        messages.success(request, _('أُرسل البند للعميل بانتظار موافقته (الرسالة جاهزة في صندوق الرسائل).'))
    else:
        messages.error(request, _('بيانات البند غير صحيحة: ') + ' '.join(sum(form.errors.values(), [])))
    return _back_to_order(request, o)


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
    for use in PackageUse.objects.filter(order=order).select_related('purchase', 'item'):
        use.purchase.remaining += 1      # the visit goes back to the customer's package
        use.purchase.save(update_fields=['remaining'])
        item = use.item
        use.delete()
        item.delete()
    if not order.stock_deducted:
        return
    with transaction.atomic():
        apply_stock_delta(order, order_parts(order), {}, user=user, note=_('إلغاء الأمر #%(n)s') % {'n': order.number})
        order.stock_deducted = False
        order.save(update_fields=['stock_deducted'])


def _apply_status(o, new, request=None, by=''):
    """Change status with the floor side effects: job clock, bay, stock on delivery, timestamps, customer message, audit."""
    old = o.status
    fields = ['status', 'updated_at'] + flow.approval_fields(o, new, by or (request.user.display_name() if request is not None else ''))
    o.status = new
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
    if new in flow.BEFORE_APPROVAL + ('approved',) or (old == 'ready' and new == 'in_progress'):
        o.assignments.update(done_at=None)   # the work is open again: nobody's part counts as finished
    if new == 'delivered':
        _on_delivered(o)
    elif new == 'cancelled':
        _on_cancelled(o, request.user if request is not None else None)
    if new != old:
        ws = o.workshop
        url = f'/t/{o.token}/'
        if request is not None:
            url = request.build_absolute_uri(url)
        enqueue(ws, o.customer.phone, status_text(new, lang=customer_lang.of(o.customer), plate=o.vehicle.plate, shop=ws.name, url=url), f'status:{new}', order=o)
        if request is not None:
            audit(request, 'order_status', f'#{o.number}', f'{old} → {new}')


@workshop_required
@require_POST
def set_status(request, pk):
    o = _order(request, pk)
    new = request.POST.get('status')
    if new in dict(WorkOrder.STATUSES) and new != o.status:
        reason = request.POST.get('reason', '').strip()[:200]
        flow.check(o, new, request.user, reason)
        if new == 'ready' and request.user.role == 'technician':
            # a shared car is ready only when every technician on it has finished their own part
            o.assignments.filter(user=request.user, done_at__isnull=True).update(done_at=timezone.now())
            if o.assignments.filter(done_at__isnull=True).exists():
                audit(request, 'order_part_done', f'#{o.number}', request.user.display_name())
                messages.success(request, _('سُجّل إنهاء جزئك. تصبح السيارة جاهزة عندما ينهي بقية الفنيين.'))
                return back(request, o)
        if new == 'cancelled':
            o.cancel_reason = reason
            o.save(update_fields=['cancel_reason'])
        _apply_status(o, new, request)
    return back(request, o)


CUSTOMER_LINK = 'customer'     # stored as approved_by when the customer pressed «approve» on their own link


def _customer_log(order, action, detail):
    ActivityLog.objects.create(workshop=order.workshop, user=None, action=action, target=f'#{order.number}', detail=str(detail)[:300])


@customer_page(lambda token: WorkOrder.objects.filter(token=token).values_list('customer__language', flat=True).first())
def track(request, token):
    """Public page for the customer: status, quote, extra-work approvals, photos, rating. No login."""
    o = get_object_or_404(WorkOrder.objects.select_related('vehicle', 'workshop'), token=token)
    if request.method == 'POST':
        action = request.POST.get('action')
        seen = request.POST.get('total', '')
        if action in ('approve', 'reject') and o.status == 'quoted':
            if action == 'approve' and seen and seen != f'{o.total:.2f}':
                messages.error(request, _('تغيّر عرض السعر أثناء فتحك للصفحة. راجعه ثم وافق.'))
            elif action == 'approve':
                _apply_status(o, 'approved', request, by=CUSTOMER_LINK)
                _customer_log(o, 'customer_approved', f'{o.total:.2f}')
            else:
                _apply_status(o, 'received', request, by=CUSTOMER_LINK)
                why = request.POST.get('why', '').strip()[:300]
                OrderNote.objects.create(order=o, user=None, text=_('العميل رفض عرض السعر (%(t)s). %(why)s') % {'t': money(o.total), 'why': why})
                _customer_log(o, 'customer_rejected', why or f'{o.total:.2f}')
                messages.success(request, _('وصل ردك إلى الورشة، وستتواصل معك.'))
        elif action in ('approve_extra', 'decline_extra'):
            item = o.items.filter(pk=whole(request.POST.get('item')) or 0, approval='pending').first()
            if item and not hasattr(o, 'invoice'):
                item.approval = 'approved' if action == 'approve_extra' else 'declined'
                item.save(update_fields=['approval'])
                if action == 'approve_extra' and o.approved_total is not None:
                    o.approved_total += item.total
                    o.save(update_fields=['approved_total'])
                _customer_log(o, 'customer_' + item.approval, f'{item.description} · {item.total:.2f}')
        elif action == 'rate' and o.status == 'delivered' and not hasattr(o, 'rating'):
            stars = whole(request.POST.get('stars'), maximum=5) or 0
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


@no_write_lock
@workshop_required
@require_POST
def diagnose(request, pk):
    o = _order(request, pk)
    try:
        with ai.slot(request.workshop):
            result, usage = ai.diagnose(o)
    except ai.DiagnosisError as e:
        messages.error(request, str(e))
        return redirect('orders:detail', pk=o.pk)
    Diagnosis.objects.create(order=o, result=result, model=usage.model, provider=usage.provider,
                             input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
    return redirect(reverse('orders:detail', args=[o.pk]) + '?diag=1')


@no_write_lock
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
        with ai.slot(request.workshop):
            text, usage = ai.explain_for_customer(o, d.result)
    except ai.DiagnosisError as e:
        messages.error(request, str(e))
        return redirect('orders:detail', pk=o.pk)
    _record(request.workshop, 'explain', o, {'text': text}, usage)
    return redirect(reverse('orders:detail', args=[o.pk]) + '?diag=1')


def _suggestions(order, diagnosis):
    """The diagnosis's suggested lines for the quote form: which are already on the quote, and the stock price if known."""
    if not diagnosis:
        return []
    quoted = {fold(i.description) for i in order.items.all()}
    stock = {fold(p.name): p for p in Part.objects.filter(workshop=order.workshop)}
    rows = []
    for idx, line in enumerate(diagnosis.result.get('suggested_items', [])):
        part = stock.get(fold(line.get('description'))) if line.get('kind') == 'part' else None
        rows.append({**line, 'idx': idx, 'quoted': fold(line.get('description')) in quoted, 'part': part})
    return rows


@workshop_required
@require_POST
def apply_suggestions(request, pk, diag_pk):
    """Add the ticked suggested lines to the quote. Each needs a price, and a line already quoted is not added again;
    when a price is missing nothing at all is added."""
    o = _order(request, pk)
    if o.is_locked:
        messages.error(request, _('لا يمكن تعديل البنود بعد موافقة العميل.'))
        return redirect('orders:detail', pk=o.pk)
    d = get_object_or_404(Diagnosis, pk=diag_pk, order=o)
    rows = {str(r['idx']): r for r in _suggestions(o, d)}
    chosen, missing, seen, repeated = [], [], set(), 0
    for idx in request.POST.getlist('pick'):
        row = rows.get(idx)
        if row is None:
            continue
        key = fold(row['description'])
        if row['quoted'] or key in seen:
            repeated += 1
            continue
        seen.add(key)
        if has(request.user, 'orders.item_price'):
            raw = request.POST.get(f'price_{idx}', '').strip()
            price = number(raw) if raw else None
        else:
            price = row['part'].price if row['part'] else None
        if price is None:
            missing.append(row['description'])
        else:
            chosen.append((row, price))
    if missing:
        messages.error(request, _('لم يُضف شيء: اكتب سعراً صحيحاً للبنود: %(names)s') % {'names': '، '.join(missing)})
        return redirect(reverse('orders:detail', args=[o.pk]) + '?diag=1')
    for row, price in chosen:
        part = row['part']
        WorkOrderItem.objects.create(order=o, kind=row['kind'], description=row['description'][:300],
                                     quantity=Decimal(str(row['quantity'])), unit_price=price,
                                     part=part, unit_cost=part.cost if part else 0)
        audit(request, 'item_add', f'#{o.number}', f"{row['description']} × {row['quantity']} @ {price}")
    if chosen:
        messages.success(request, _('تمت إضافة %(n)s بند للعرض.') % {'n': len(chosen)})
    elif repeated:
        messages.info(request, _('البنود المحددة مضافة للعرض من قبل.'))
    else:
        messages.error(request, _('حدد البنود المطلوب إضافتها.'))
    return redirect(reverse('orders:detail', args=[o.pk]) + '#quote')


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


@no_write_lock
@workshop_required
@require_POST
def photo_analyze(request, pk, photo_pk):
    o = _order(request, pk)
    photo = get_object_or_404(OrderPhoto, pk=photo_pk, order=o)
    try:
        with ai.slot(request.workshop):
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


@no_write_lock
@workshop_required
def obd_lookup(request):
    result = None
    code = request.POST.get('code', '').strip().upper()[:10] if request.method == 'POST' else ''
    vehicles = Vehicle.objects.filter(workshop=request.workshop).select_related('customer')
    if request.method == 'POST' and code:
        vehicle = vehicles.filter(pk=request.POST.get('vehicle') or 0).first()
        try:
            with ai.slot(request.workshop):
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
            'customer_id': v.customer_id, 'customer_name': v.customer.name, 'customer_phone': v.customer.phone,
            'customer_qid': v.customer.qid,
            'last_visit': f'{last.created_at:%Y-%m-%d}' if last else '', 'last_odometer': last.odometer if last else ''}


@workshop_required
def quick_lookup(request):
    v = _vehicle_by_plate(request.workshop, _norm_plate(request.GET.get('plate')))
    return JsonResponse(_vehicle_json(v) if v else {'found': False})


@no_write_lock
@workshop_required
@require_POST
def quick_plate(request):
    """Photo of the plate/car -> plate number + make/model (Claude vision), plus the existing customer if known."""
    f = request.FILES.get('image')
    if not f:
        return JsonResponse({'error': _('لم تصل صورة.')}, status=400)
    try:
        with ai.slot(request.workshop):
            result, usage = ai.identify_plate(f.read(), f.content_type)
    except ai.DiagnosisError as e:
        return JsonResponse({'error': str(e)}, status=400)
    _record(request.workshop, 'plate', None, result, usage)
    plate = _norm_plate(result.get('plate'))
    v = _vehicle_by_plate(request.workshop, plate)
    out = {'plate': plate, 'type': result.get('type', ''), 'make': result.get('make', ''), 'model': result.get('model', ''),
           'confidence': result.get('confidence'), 'notes': result.get('notes', ''), 'existing': _vehicle_json(v) if v else None}
    return JsonResponse(out)


def _quick_context(post, workshop=None):
    # the «someone else with the same name» box is offered only when the typed name is registered
    twin = bool(workshop and not post.get('customer_id') and matching.by_name(workshop, post.get('customer_name')))
    return {'post': post, 'twin_name': twin, 'ai_enabled': ai.is_enabled(), 'ai_vision': ai.vision_enabled(),
            'plate_styles': PlateStyle.objects.filter(is_active=True)}


@no_write_lock
@workshop_required
def quick_reception(request):
    if request.method == 'POST':
        p = request.POST
        plate = _norm_plate(p.get('plate'))
        complaint = p.get('complaint', '').strip()
        vehicle = _vehicle_by_plate(request.workshop, plate)
        error = None
        if plate and Vehicle.objects.filter(workshop=request.workshop, plate__iexact=plate).count() > 1:
            error = _('هذه اللوحة مسجلة لأكثر من سيارة. افتح الأمر من صفحة العميل الصحيح.')
        elif not plate:
            error = _('اكتب رقم اللوحة أو صوّرها.')
        elif not complaint:
            error = _('اكتب شكوى العميل (يمكنك الإملاء بالصوت).')
        qid = matching.clean_qid(p.get('customer_qid'))
        if not error and qid is None:
            error = _('الرقم الشخصي أرقام فقط (من %(a)s إلى %(b)s خانة).') % {'a': matching.QID_MIN, 'b': matching.QID_MAX}
        owner, note = None, ''
        if not error and not vehicle:
            owner, error, note = matching.resolve(
                request.workshop, name=p.get('customer_name', '').strip()[:200], phone=p.get('customer_phone', '').strip()[:30],
                qid=qid, customer_id=whole(p.get('customer_id')), confirmed_new=bool(p.get('new_customer')))
        elif not error and qid and not vehicle.customer.qid:
            holder = matching.by_qid(request.workshop, qid, exclude=vehicle.customer_id)
            if holder:
                error = _('هذا الرقم الشخصي مسجل للعميل «%(n)s».') % {'n': holder.name}
        if error:
            messages.error(request, error)
            return render(request, 'workorders/quick.html', _quick_context(p, request.workshop))
        with transaction.atomic():
            lock_workshop(request.workshop.pk)   # numbering and the customer / car lookup, not the AI call below
            vehicle = _vehicle_by_plate(request.workshop, plate)
            if not vehicle:
                if not owner:   # looked up again under the lock: the same new customer may just have been saved
                    owner, error, note = matching.resolve(
                        request.workshop, name=p.get('customer_name', '').strip()[:200], phone=p.get('customer_phone', '').strip()[:30],
                        qid=qid, confirmed_new=bool(p.get('new_customer')))
                    if error:
                        messages.error(request, error)
                        return render(request, 'workorders/quick.html', _quick_context(p, request.workshop))
                customer = owner or Customer.objects.create(
                    workshop=request.workshop, name=p['customer_name'].strip()[:200], phone=p['customer_phone'].strip()[:30], qid=qid,
                    language=p.get('customer_language') if p.get('customer_language') in customer_lang.CODES
                    else customer_lang.DEFAULT)
                if note:
                    messages.info(request, note)
            else:
                customer = vehicle.customer
            if qid and not customer.qid:
                customer.qid = qid
                customer.save(update_fields=['qid'])
            if not vehicle:
                year = whole(p.get('year'), minimum=1900, maximum=2100)
                vehicle = Vehicle.objects.create(workshop=request.workshop, customer=customer, plate=plate, plate_style=PlateStyle.objects.filter(pk=p.get('plate_style') or 0, is_active=True).first(),
                                                 make=p.get('make', '').strip()[:50], model=p.get('model', '').strip()[:50], year=year)
            odo = whole(p.get('odometer'), minimum=1, maximum=9_999_999)
            order = WorkOrder.objects.create(workshop=request.workshop, customer=vehicle.customer, vehicle=vehicle,
                                             odometer=odo, complaint=complaint, zones=clean_zones(p.get('zones', '')))
        if p.get('diagnose') and ai.is_enabled():
            try:
                with ai.slot(request.workshop):
                    result, usage = ai.diagnose(order)
                Diagnosis.objects.create(order=order, result=result, model=usage.model, provider=usage.provider,
                                         input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
            except ai.DiagnosisError as e:
                messages.error(request, _('تم فتح الأمر، لكن التشخيص تعذّر: %(e)s') % {'e': e})
        return redirect('orders:detail', pk=order.pk)
    return render(request, 'workorders/quick.html', _quick_context({}))


QUEUE_SHOWN = 40     # the waiting column shows this many; the rest are one click away in the orders list


# ── Live bay board ──────────────────────────────────────────────────
@workshop_required
def bays_board(request):
    ws = request.workshop
    bays = list(Bay.objects.filter(workshop=ws))
    on_floor = (WorkOrder.objects.filter(workshop=ws).exclude(status__in=('delivered', 'cancelled'))
                .select_related('vehicle', 'customer').prefetch_related('assignments__user'))
    if request.user.role == 'technician':
        on_floor = on_floor.filter(assignments__user=request.user)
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
    return render(request, 'workorders/bays.html', {
        'bays': bays, 'queue': queue[:QUEUE_SHOWN], 'queue_total': len(queue), 'ready': ready,
        'bays_free': sum(1 for b in bays if not b.order)})


@workshop_required
@require_POST
def bay_create(request):
    name = request.POST.get('name', '').strip()[:60]
    if name:
        n = Bay.objects.filter(workshop=request.workshop).count()
        Bay.objects.create(workshop=request.workshop, name=name, position=n)
    return redirect('orders:bays')


@workshop_required
@require_POST
def bay_delete(request, pk):
    bay = get_object_or_404(Bay, pk=pk, workshop=request.workshop)
    if bay.orders.exclude(status__in=('delivered', 'cancelled')).exists():
        messages.error(request, _('المنصة مشغولة، أخلِها أولاً.'))
    else:
        bay.delete()
    return redirect('orders:bays')


@workshop_required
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
    if o.status == 'approved' and has(request.user, 'orders.status'):   # approved car on the lift -> work starts
        _apply_status(o, 'in_progress')
    elif o.status == 'in_progress' and not o.started_at:
        o.started_at = timezone.now()
        o.save(update_fields=['started_at'])
    return done(True)


@workshop_required
@require_POST
def order_estimate(request, pk):
    o = _order(request, pk)
    m = whole(request.POST.get('minutes'), maximum=60 * 24) or 0
    o.estimated_minutes = m if 0 < m <= 60 * 24 else None
    o.save(update_fields=['estimated_minutes', 'updated_at'])
    return redirect('orders:bays')
