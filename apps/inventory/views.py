from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.decorators import STAFF, workshop_required
from apps.core.templatetags.wa import wa_url
from .forms import PartForm, SupplierForm
from .models import Part, PurchaseLine, PurchaseOrder, StockMovement, Supplier, move_stock
from django.utils.translation import gettext as _


@workshop_required(roles=STAFF)
def part_list(request):
    q = request.GET.get('q', '').strip()
    parts = Part.objects.filter(workshop=request.workshop)
    if q:
        parts = parts.filter(Q(name__icontains=q) | Q(sku__icontains=q))
    if request.GET.get('low'):
        parts = parts.filter(quantity__lte=F('min_quantity'))
    return render(request, 'inventory/list.html', {'parts': parts, 'q': q, 'low': request.GET.get('low')})


@workshop_required(roles=STAFF)
def part_save(request, pk=None):
    part = get_object_or_404(Part, pk=pk, workshop=request.workshop) if pk else None
    before = part.quantity if part else Decimal('0')  # read before the form mutates the instance
    form = PartForm(request.POST or None, instance=part, workshop=request.workshop)
    if request.method == 'POST' and form.is_valid():
        p = form.save(commit=False)
        p.workshop = request.workshop
        p.save()
        if p.quantity != before:  # a quantity typed into the edit form is still a stock change: keep the trail
            delta = p.quantity - before
            audit(request, 'stock_edit', p.name, f'{before} → {p.quantity}')
            StockMovement.objects.create(part=p, delta=delta, balance_after=p.quantity, user=request.user,
                                         reason='receive' if delta > 0 else 'adjust')
        return redirect('inventory:list')
    return render(request, 'form.html', {'form': form, 'title': _('تعديل قطعة') if part else _('قطعة جديدة')})


@workshop_required(roles=STAFF)
@require_POST
def part_adjust(request, pk):
    """Receive stock (positive) or correct it (negative)."""
    part = get_object_or_404(Part, pk=pk, workshop=request.workshop)
    try:
        delta = Decimal(request.POST.get('delta', '0'))
    except InvalidOperation:
        messages.error(request, _('كمية غير صحيحة.'))
        return redirect('inventory:list')
    if delta:
        move_stock(part, delta, 'receive' if delta > 0 else 'adjust', user=request.user)
        audit(request, 'stock_adjust', part.name, f'{delta:+} → {part.quantity}')
        if part.is_low:
            messages.warning(request, _('تنبيه: كمية «%(name)s» منخفضة (%(q)s).') % {'name': part.name, 'q': part.quantity.normalize()})
    return redirect('inventory:list')


@workshop_required(roles=STAFF)
def part_history(request, pk):
    part = get_object_or_404(Part, pk=pk, workshop=request.workshop)
    moves = part.movements.select_related('order', 'user')[:200]
    return render(request, 'inventory/history.html', {'part': part, 'moves': moves})


# ── suppliers ───────────────────────────────────────────────────────
@workshop_required(roles=STAFF)
def supplier_list(request):
    return render(request, 'inventory/suppliers.html', {'suppliers': Supplier.objects.filter(workshop=request.workshop)})


@workshop_required(roles=STAFF)
def supplier_save(request, pk=None):
    sup = get_object_or_404(Supplier, pk=pk, workshop=request.workshop) if pk else None
    form = SupplierForm(request.POST or None, instance=sup)
    if request.method == 'POST' and form.is_valid():
        x = form.save(commit=False)
        x.workshop = request.workshop
        x.save()
        return redirect('inventory:suppliers')
    return render(request, 'form.html', {'form': form, 'title': _('تعديل مورّد') if sup else _('مورّد جديد')})


# ── purchase orders ─────────────────────────────────────────────────
@workshop_required(roles=STAFF)
def po_list(request):
    pos = PurchaseOrder.objects.filter(workshop=request.workshop).select_related('supplier').prefetch_related('lines')
    low = Part.objects.filter(workshop=request.workshop, quantity__lte=F('min_quantity')).count()
    return render(request, 'inventory/po_list.html', {'pos': pos, 'low': low})


@workshop_required(roles=STAFF)
@require_POST
def po_from_low(request):
    """One draft order per supplier for every low part that is not already on an open order."""
    ws = request.workshop
    on_order = set(PurchaseLine.objects.filter(po__workshop=ws, po__status__in=('draft', 'sent')).values_list('part_id', flat=True))
    groups = {}
    for p in Part.objects.filter(workshop=ws, quantity__lte=F('min_quantity')).exclude(pk__in=on_order):
        groups.setdefault(p.supplier_id, []).append(p)
    with transaction.atomic():
        for sup_id, parts in groups.items():
            po = PurchaseOrder.objects.create(workshop=ws, supplier_id=sup_id)
            for p in parts:  # top up to twice the alert level
                qty = max(p.min_quantity * 2 - p.quantity, 1)
                PurchaseLine.objects.create(po=po, part=p, quantity=qty, unit_cost=p.cost)
    if groups:
        audit(request, 'po_from_low', '', f'{len(groups)}')
        messages.success(request, _('أُنشئت %(n)s مسودة أمر شراء.') % {'n': len(groups)})
    else:
        messages.info(request, _('لا توجد قطع منخفضة تحتاج أمر شراء جديد.'))
    return redirect('inventory:po_list')


@workshop_required(roles=STAFF)
def po_detail(request, pk):
    po = get_object_or_404(PurchaseOrder.objects.select_related('supplier').prefetch_related('lines__part'), pk=pk, workshop=request.workshop)
    ws = request.workshop
    wa = ''
    if po.supplier and po.supplier.phone:
        lines = '\n'.join(f'- {l.part.name} × {l.quantity.normalize()}' for l in po.lines.all())
        wa = wa_url(po.supplier.phone, _('طلب شراء رقم {n} من {shop}:\n{lines}').format(n=po.number, shop=ws.name, lines=lines), ws.phone_country_code)
    return render(request, 'inventory/po_detail.html', {
        'po': po, 'wa': wa, 'parts': Part.objects.filter(workshop=ws), 'editable': po.status == 'draft',
        'suppliers': Supplier.objects.filter(workshop=ws)})


@workshop_required(roles=STAFF)
@require_POST
def po_update(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk, workshop=request.workshop)
    action = request.POST.get('action')
    if action == 'save' and po.status == 'draft':
        for l in po.lines.all():
            if request.POST.get(f'remove_{l.pk}'):
                l.delete()
                continue
            try:
                q, c = Decimal(request.POST.get(f'qty_{l.pk}', l.quantity)), Decimal(request.POST.get(f'cost_{l.pk}', l.unit_cost))
            except InvalidOperation:
                continue
            if q > 0 and c >= 0:
                l.quantity, l.unit_cost = q, c
                l.save(update_fields=['quantity', 'unit_cost'])
        sup = request.POST.get('supplier')
        po.supplier = Supplier.objects.filter(pk=sup or 0, workshop=request.workshop).first()
        po.note = request.POST.get('note', '')[:200]
        po.save()
    elif action == 'add' and po.status == 'draft':
        part = Part.objects.filter(pk=request.POST.get('part') or 0, workshop=request.workshop).first()
        try:
            qty = Decimal(request.POST.get('quantity', '1'))
        except InvalidOperation:
            qty = Decimal('0')
        if part and qty > 0 and not po.lines.filter(part=part).exists():
            PurchaseLine.objects.create(po=po, part=part, quantity=qty, unit_cost=part.cost)
    elif action == 'send' and po.status == 'draft':
        po.status = 'sent'
        po.save(update_fields=['status'])
    elif action == 'cancel' and po.status in ('draft', 'sent'):
        po.status = 'cancelled'
        po.save(update_fields=['status'])
    elif action == 'receive' and po.status in ('draft', 'sent'):
        with transaction.atomic():
            for l in po.lines.select_related('part'):
                move_stock(l.part, l.quantity, 'receive', user=request.user)
                if l.unit_cost > 0 and l.part.cost != l.unit_cost:  # keep the part's buying price current
                    l.part.cost = l.unit_cost
                    l.part.save(update_fields=['cost'])
            po.status, po.received_at = 'received', timezone.now()
            po.save(update_fields=['status', 'received_at'])
        audit(request, 'po_receive', f'PO #{po.number}', f'{po.lines.count()} lines')
        messages.success(request, _('تم استلام أمر الشراء وتحديث المخزن.'))
    return redirect('inventory:po_detail', pk=po.pk)
