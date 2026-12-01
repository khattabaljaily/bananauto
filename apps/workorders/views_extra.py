"""Inspection checklist, customer signature and insurance claim files for work orders."""
import base64
import binascii
import io
from decimal import Decimal, InvalidOperation

import qrcode
import qrcode.image.svg
from django import forms
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.decorators import STAFF, workshop_required
from apps.core.templatetags.wa import wa_url
from . import inspection as insp
from .zones import ZONES
from .models import InsuranceClaim, Inspection, Signature, WorkOrder

MAX_SIGNATURE_BYTES = 400_000
PNG_MAGIC = b'\x89PNG\r\n\x1a\n'


def _order(request, pk):
    """The order within this workshop; a technician only reaches the orders assigned to them."""
    qs = WorkOrder.objects.select_related('customer', 'vehicle', 'workshop').filter(workshop=request.workshop)
    if request.user.role == 'technician':
        qs = qs.filter(assignments__user=request.user)
    return get_object_or_404(qs, pk=pk)


def _stage(stage):
    if stage not in ('in', 'out'):
        from django.http import Http404
        raise Http404
    return stage


# ── inspection ──────────────────────────────────────────────────────
@workshop_required
def inspect(request, pk, stage):
    o, stage = _order(request, pk), _stage(stage)
    ins = Inspection.objects.filter(order=o, stage=stage).first()
    if request.method == 'POST':
        if o.status == 'cancelled':
            messages.error(request, _('الأمر ملغي.'))
            return redirect('orders:detail', pk=o.pk)
        results = insp.clean_results(request.POST)
        fuel = request.POST.get('fuel', '')
        ins = ins or Inspection(order=o, stage=stage, created_by=request.user)
        ins.results = results
        ins.fuel = fuel if fuel in dict(insp.FUEL) else ''
        ins.notes = request.POST.get('notes', '').strip()[:500]
        ins.public = bool(request.POST.get('public'))
        ins.save()
        audit(request, 'inspection', f'#{o.number}', f'{stage}: {len(results)} points')
        messages.success(request, _('تم حفظ الفحص.'))
        return redirect('orders:detail', pk=o.pk)
    results = ins.results if ins else {}
    return render(request, 'workorders/inspect.html', {
        'order': o, 'stage': stage, 'stage_label': dict(insp.STAGES)[stage], 'ins': ins, 'groups': insp.grouped(results),
        'levels': insp.LEVELS, 'fuels': insp.FUEL})


def inspection_context(order):
    """What the detail / track / claim pages need to show the inspections of an order."""
    out = []
    labels = dict(insp.STAGES)
    for i in order.inspections.all():
        out.append({'obj': i, 'label': labels.get(i.stage, i.stage), 'groups': insp.grouped(i.results),
                    'findings': insp.findings(i.results), 'summary': insp.summary(i.results), 'fuel': dict(insp.FUEL).get(i.fuel, '')})
    return out


# ── signature ───────────────────────────────────────────────────────
@workshop_required(roles=STAFF)
def sign(request, pk, stage):
    o, stage = _order(request, pk), _stage(stage)
    existing = Signature.objects.filter(order=o, stage=stage).first()
    if request.method == 'POST':
        raw = request.POST.get('image', '')
        data = None
        if raw.startswith('data:image/png;base64,'):
            try:
                data = base64.b64decode(raw.split(',', 1)[1], validate=True)
            except (binascii.Error, ValueError):
                data = None
        if not data or not data.startswith(PNG_MAGIC) or len(data) > MAX_SIGNATURE_BYTES:
            messages.error(request, _('التوقيع غير صالح، حاول مرة أخرى.'))
            return redirect('orders:sign', pk=o.pk, stage=stage)
        if existing:
            existing.image.delete(save=False)
            existing.delete()
        sig = Signature(order=o, stage=stage, signer_name=request.POST.get('signer_name', '').strip()[:120] or o.customer.name)
        sig.image.save(f'sig-{o.pk}-{stage}.png', ContentFile(data), save=True)
        audit(request, 'signature', f'#{o.number}', stage)
        messages.success(request, _('تم حفظ توقيع العميل.'))
        return redirect('orders:detail', pk=o.pk)
    return render(request, 'workorders/sign.html', {
        'order': o, 'stage': stage, 'existing': existing,
        'stage_label': _('إقرار استلام السيارة بحالتها المسجلة') if stage == 'in' else _('إقرار تسلّم السيارة بعد الإصلاح')})


@workshop_required(roles=STAFF)
@require_POST
def sign_delete(request, pk, stage):
    o, stage = _order(request, pk), _stage(stage)
    sig = Signature.objects.filter(order=o, stage=stage).first()
    if sig:
        sig.image.delete(save=False)
        sig.delete()
        audit(request, 'signature_delete', f'#{o.number}', stage)
    return redirect('orders:detail', pk=o.pk)


# ── insurance claims ────────────────────────────────────────────────
class ClaimForm(forms.ModelForm):
    class Meta:
        model = InsuranceClaim
        fields = ('insurer', 'policy_no', 'claim_no', 'incident_date', 'incident_note', 'status', 'approved_amount')
        widgets = {'incident_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'incident_note': forms.Textarea(attrs={'rows': 4})}


def _claim_data(claim):
    o = claim.order
    items = [i for i in o.items.all() if i.approval == 'approved']
    return {
        'claim': claim, 'order': o, 'ws': claim.workshop, 'items': items, 'total': sum((i.total for i in items), Decimal('0')),
        'photos': list(o.photos.all()), 'inspections': inspection_context(o), 'signatures': list(o.signatures.all()),
        'zones': [str(l) for z, l in ZONES if z in o.zones]}


@workshop_required(roles=STAFF)
def claims(request):
    qs = InsuranceClaim.objects.filter(workshop=request.workshop).select_related('order__vehicle', 'order__customer')
    status = request.GET.get('status', '')
    if status in dict(InsuranceClaim.STATUSES):
        qs = qs.filter(status=status)
    counts = {r['status']: r['n'] for r in InsuranceClaim.objects.filter(workshop=request.workshop).values('status').annotate(n=Count('id'))}
    return render(request, 'workorders/claims.html', {
        'items': list(qs[:500]), 'status': status, 'total': sum(counts.values()),
        'tabs': [(code, label, counts.get(code, 0)) for code, label in InsuranceClaim.STATUSES]})


@workshop_required(roles=STAFF)
def claim_create(request, order_pk):
    o = _order(request, order_pk)
    form = ClaimForm(request.POST or None, initial={'incident_date': o.created_at.date()})
    if request.method == 'POST' and form.is_valid():
        c = form.save(commit=False)
        c.workshop, c.order = request.workshop, o
        c.save()
        audit(request, 'claim_create', f'#{o.number}', f'{c.insurer} / {c.number}')
        return redirect('orders:claim', pk=c.pk)
    return render(request, 'workorders/claim_form.html', {'form': form, 'order': o, 'claim': None})


@workshop_required(roles=STAFF)
def claim_detail(request, pk):
    c = get_object_or_404(InsuranceClaim.objects.select_related('order__vehicle', 'order__customer', 'workshop'), pk=pk, workshop=request.workshop)
    form = ClaimForm(request.POST or None, instance=c)
    if request.method == 'POST' and form.is_valid():
        form.save()
        audit(request, 'claim_update', f'#{c.order.number}', f'{c.insurer} → {c.status}')
        messages.success(request, _('تم حفظ ملف المطالبة.'))
        return redirect('orders:claim', pk=c.pk)
    url = request.build_absolute_uri(f'/c/{c.token}/')
    ws = request.workshop
    return render(request, 'workorders/claim_form.html', {
        'form': form, 'order': c.order, 'claim': c, 'public_url': url,
        'wa': wa_url('', _('ملف مطالبة التأمين لسيارة %(plate)s من %(shop)s:\n%(url)s') % {'plate': c.order.vehicle.plate, 'shop': ws.name, 'url': url}, ws.phone_country_code)})


@workshop_required(roles=STAFF)
@require_POST
def claim_delete(request, pk):
    c = get_object_or_404(InsuranceClaim, pk=pk, workshop=request.workshop)
    audit(request, 'claim_delete', f'#{c.order.number}', c.insurer)
    c.delete()
    return redirect('orders:claims')


def _claim_render(request, claim, staff):
    url = request.build_absolute_uri(f'/c/{claim.token}/')
    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
    ctx = _claim_data(claim)
    ctx.update({'qr_svg': buf.getvalue().decode(), 'staff': staff, 'url': url})
    return render(request, 'workorders/claim_print.html', ctx)


@workshop_required(roles=STAFF)
def claim_print(request, pk):
    c = get_object_or_404(InsuranceClaim.objects.select_related('order__vehicle', 'order__customer', 'workshop'), pk=pk, workshop=request.workshop)
    return _claim_render(request, c, True)


def claim_public(request, token):
    c = get_object_or_404(InsuranceClaim.objects.select_related('order__vehicle', 'order__customer', 'workshop'), token=token)
    if not c.workshop.is_active:
        return render(request, 'suspended.html', status=403)
    return _claim_render(request, c, False)
