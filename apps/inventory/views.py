from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Exists, F, Max, OuterRef, Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.removal import remove
from apps.core.dates import day_range
from apps.accounts.perms import has, require
from apps.core.decorators import workshop_required
from apps.core.guard import safe_next
from apps.core.numbers import MAX_QTY, number
from apps.core.templatetags.wa import wa_url
from apps.finance.models import Cashbox
from apps.finance.services import ensure_cashboxes
from .forms import PartForm, SupplierForm
from .models import (Part, PurchaseLine, PurchaseOrder, StockCount, StockMovement, Supplier, move_stock, reserved_map,
                     reverse_movement)
from django.utils.translation import gettext as _


@workshop_required
def part_list(request):
    q = request.GET.get('q', '').strip()
    parts = Part.objects.filter(workshop=request.workshop)
    if q:
        parts = parts.filter(Q(name__icontains=q) | Q(sku__icontains=q))
    if request.GET.get('low'):
        parts = parts.filter(quantity__lte=F('min_quantity'))
    reserved = reserved_map(request.workshop)
    rows = [(p, reserved.get(p.pk, Decimal('0')), p.quantity - reserved.get(p.pk, Decimal('0'))) for p in parts]
    return render(request, 'inventory/list.html', {'rows': rows, 'q': q, 'low': request.GET.get('low')})


@workshop_required
def part_save(request, pk=None):
    part = get_object_or_404(Part, pk=pk, workshop=request.workshop) if pk else None
    form = PartForm(request.POST or None, instance=part, workshop=request.workshop)
    for field, key in (('cost', 'parts.cost'), ('price', 'parts.price'), ('quantity', 'parts.opening')):
        if field in form.fields and not has(request.user, key):
            del form.fields[field]          # the saved value stays as it is
    if request.method == 'POST' and form.is_valid():
        p = form.save(commit=False)
        p.workshop = request.workshop
        opening = Decimal('0')
        if not part:   # a starting quantity is the first movement of the part, so its card adds up from day one
            opening, p.quantity = form.cleaned_data.get('quantity') or Decimal('0'), Decimal('0')
        p.save()
        if opening:
            move_stock(p, opening, 'opening', user=request.user, unit_cost=p.cost)
            audit(request, 'stock_opening', p.name, opening)
        return redirect('inventory:list')
    return render(request, 'form.html', {'form': form, 'title': _('تعديل قطعة') if part else _('قطعة جديدة'),
                                         'delete_url': reverse('inventory:delete', args=[part.pk]) if part and has(request.user, 'parts.delete') else ''})


def _decimal(raw, maximum=MAX_QTY):
    """A quantity or price as typed: never negative, never NaN, never beyond the column."""
    return number(raw, maximum=maximum)


@workshop_required
def stock_move(request):
    """One form for the manual movements that have no job behind them: direct purchase, return to supplier, damaged / lost."""
    ws = request.workshop
    ensure_cashboxes(ws.pk)
    # customer returns are not here on purpose: a part sold on an invoice comes back by editing that invoice, which
    # returns it to stock and corrects the invoice together
    kinds = [(code, label) for code, label, key in (
        ('purchase', _('شراء مباشر'), 'stock.purchase'), ('return_out', _('مرتجع لمورّد'), 'stock.return'),
        ('damage', _('تالف / فاقد'), 'stock.damage')) if has(request.user, key)]
    parts = Part.objects.filter(workshop=ws)
    boxes = Cashbox.objects.filter(workshop=ws, is_active=True)
    suppliers = Supplier.objects.filter(workshop=ws)
    if request.method == 'POST':
        p = request.POST
        kind = p.get('kind')
        if kind in ('purchase', 'return_out', 'damage') and kind not in dict(kinds):
            raise PermissionDenied
        part = parts.filter(pk=p.get('part') or 0).first()
        qty = _decimal(p.get('quantity', ''))
        # an empty price falls back to the part's cost only for someone who may see it
        known = part.cost if part and (kind == 'damage' or has(request.user, 'parts.cost')) else None
        cost = _decimal(p.get('unit_cost', '')) if p.get('unit_cost', '') != '' else known
        sup = suppliers.filter(pk=p.get('supplier') or 0).first()
        box = boxes.filter(pk=p.get('cashbox') or 0).first()
        error = None
        if kind not in dict(kinds) or not part or not qty or qty <= 0:
            error = _('اختر النوع والقطعة واكتب كمية صحيحة.')
        elif kind in ('purchase', 'return_out') and (cost is None or cost < 0):
            error = _('اكتب سعر الوحدة.')
        elif kind == 'purchase' and not (sup or box):
            error = _('اختر المورّد (على الحساب) أو الخزينة التي دُفع منها.')
        elif kind == 'return_out' and not sup:
            error = _('اختر المورّد الذي أُرجعت إليه القطعة.')
        elif kind in ('return_out', 'damage') and qty > part.quantity:
            error = _('الكمية أكبر من المتوفر في المخزن (%(q)s).') % {'q': part.quantity.normalize()}
        if error:
            messages.error(request, error)
        else:
            sign = Decimal('1') if kind == 'purchase' else Decimal('-1')
            with transaction.atomic():
                m = move_stock(part, sign * qty, kind, user=request.user, note=p.get('note', '')[:200],
                               unit_cost=cost if kind in ('purchase', 'return_out') else None,
                               supplier=sup if kind in ('purchase', 'return_out') else None,
                               cashbox=box if kind in ('purchase', 'return_out') else None)
            audit(request, 'stock_move', part.name, f'{m.get_reason_display()} {m.delta:+}')
            messages.success(request, _('تم تسجيل الحركة: %(name)s.') % {'name': part.name})
            if part.is_low and sign < 0:
                messages.warning(request, _('تنبيه: كمية «%(name)s» منخفضة (%(q)s).') % {'name': part.name, 'q': part.quantity.normalize()})
            return redirect('inventory:movements')
    return render(request, 'inventory/move.html', {
        'kinds': kinds, 'parts': parts, 'boxes': boxes, 'suppliers': suppliers, 'preset': request.GET.get('part', ''),
        'kind': request.GET.get('kind') if request.GET.get('kind') in dict(kinds) else (kinds[0][0] if kinds else '')})


def _period(request, days=30):
    today = timezone.localdate()
    try:
        start = date.fromisoformat(request.GET.get('from', ''))
    except ValueError:
        start = today - timedelta(days=days)
    try:
        end = date.fromisoformat(request.GET.get('to', ''))
    except ValueError:
        end = today
    return (start, end) if start <= end else (end, start)


def _moves(ws):
    return (StockMovement.objects.filter(part__workshop=ws)
            .annotate(was_reversed=Exists(StockMovement.objects.filter(reverses=OuterRef('pk'))))
            .select_related('part', 'order', 'supplier', 'po', 'user', 'count', 'cashbox'))


@workshop_required
def movements(request):
    ws = request.workshop
    start, end = _period(request)
    t0, t1 = day_range(start, end + timedelta(days=1))
    qs = _moves(ws).filter(created_at__gte=t0, created_at__lt=t1)
    part, reason, count = request.GET.get('part') or '', request.GET.get('reason') or '', request.GET.get('count') or ''
    if count.isdigit():   # coming from a stock-count result: show that session whatever the dates
        qs = _moves(ws).filter(count_id=count)
    if part.isdigit():
        qs = qs.filter(part_id=part)
    if reason in dict(StockMovement.REASONS):
        qs = qs.filter(reason=reason)
    items = list(qs.order_by('-created_at', '-id')[:1000])
    return render(request, 'inventory/movements.html', {
        'items': items, 'start': start, 'end': end, 'parts': Part.objects.filter(workshop=ws), 'part': part,
        'reasons': StockMovement.REASONS, 'reason': reason, 'count': count,
        'value_in': sum((m.value for m in items if m.delta > 0 and not m.is_reversal), Decimal('0')),
        'value_out': sum((m.value for m in items if m.delta < 0 and not m.is_reversal), Decimal('0'))})


@workshop_required
@require_POST
def movement_reverse(request, pk):
    m = get_object_or_404(StockMovement.objects.select_related('part'), pk=pk, part__workshop=request.workshop)
    if m.is_reversal or m.reversals.exists() or m.reason not in StockMovement.REVERSIBLE or m.po_id or m.order_id:
        messages.error(request, _('لا يمكن عكس هذه الحركة.'))
    else:
        with transaction.atomic():
            reverse_movement(m, user=request.user)
        audit(request, 'stock_reverse', m.part.name, f'{m.get_reason_display()} {m.delta:+}')
        messages.success(request, _('عُكست الحركة وسُجّلت حركة معاكسة.'))
    return redirect(safe_next(request, 'inventory:movements'))


@workshop_required
def part_history(request, pk):
    """Item card: opening balance, every movement in the period, closing balance."""
    part = get_object_or_404(Part, pk=pk, workshop=request.workshop)
    start, end = _period(request, days=90)
    qs = _moves(request.workshop).filter(part=part)
    t0, t1 = day_range(start, end + timedelta(days=1))
    opening = qs.filter(created_at__lt=t0).aggregate(s=Sum('delta'))['s'] or Decimal('0')
    moves = list(qs.filter(created_at__gte=t0, created_at__lt=t1).order_by('-created_at', '-id')[:500])
    inflow = sum((m.delta for m in moves if m.delta > 0), Decimal('0'))
    outflow = -sum((m.delta for m in moves if m.delta < 0), Decimal('0'))
    return render(request, 'inventory/history.html', {
        'part': part, 'moves': moves, 'start': start, 'end': end, 'opening': opening, 'inflow': inflow, 'outflow': outflow,
        'closing': opening + inflow - outflow, 'reserved': reserved_map(request.workshop).get(part.pk, Decimal('0'))})


@workshop_required
def stock_count(request):
    """Count the shelf: type what is really there; only the differences become movements."""
    ws = request.workshop
    parts = list(Part.objects.filter(workshop=ws))
    if request.method == 'POST':
        diffs, counted = [], 0
        for part in parts:
            raw = request.POST.get(f'c_{part.pk}', '').strip()
            if raw == '':
                continue
            qty = _decimal(raw)
            if qty is None or qty < 0:
                messages.error(request, _('كمية غير صحيحة لـ «%(name)s».') % {'name': part.name})
                return redirect('inventory:count')
            counted += 1
            if qty != part.quantity:
                diffs.append((part, qty))
        if not counted:
            messages.error(request, _('اكتب الكمية الفعلية لقطعة واحدة على الأقل.'))
            return redirect('inventory:count')
        sc = None
        with transaction.atomic():
            if diffs:
                sc = StockCount.objects.create(workshop=ws, user=request.user, note=request.POST.get('note', '')[:200])
                for part, qty in diffs:
                    move_stock(part, qty - part.quantity, 'count', user=request.user, count=sc)
        audit(request, 'stock_count', f'#{sc.number}' if sc else '', f'{counted} / {len(diffs)}')
        if sc:
            messages.success(request, _('اكتمل الجرد #%(n)s: عُدّت %(c)s قطعة، وسُوّيت %(d)s فروقات.') % {'n': sc.number, 'c': counted, 'd': len(diffs)})
            return redirect(f"{reverse('inventory:movements')}?count={sc.pk}")
        messages.success(request, _('عُدّت %(c)s قطعة ولا توجد فروقات.') % {'c': counted})
        return redirect('inventory:count')
    return render(request, 'inventory/count.html', {
        'parts': parts, 'counts': StockCount.objects.filter(workshop=ws).annotate(n=Count('moves'))[:10]})


@workshop_required
def stock_report(request):
    ws = request.workshop
    cutoff = timezone.now() - timedelta(days=90)
    reserved = reserved_map(ws)
    rows, total, idle_value, low = [], Decimal('0'), Decimal('0'), 0
    for p in Part.objects.filter(workshop=ws).annotate(last=Max('movements__created_at')):
        idle = p.quantity > 0 and (p.last is None or p.last < cutoff)
        rows.append({'p': p, 'reserved': reserved.get(p.pk, Decimal('0')), 'value': p.value, 'idle': idle})
        total += max(p.value, 0)
        idle_value += max(p.value, 0) if idle else 0
        low += p.is_low
    return render(request, 'inventory/report.html', {
        'rows': rows, 'total': total, 'idle_value': idle_value, 'low': low, 'now': timezone.now()})


# ── suppliers ───────────────────────────────────────────────────────
@workshop_required
def supplier_list(request):
    return render(request, 'inventory/suppliers.html', {'suppliers': Supplier.objects.filter(workshop=request.workshop)})


@workshop_required
def supplier_save(request, pk=None):
    sup = get_object_or_404(Supplier, pk=pk, workshop=request.workshop) if pk else None
    form = SupplierForm(request.POST or None, instance=sup)
    if request.method == 'POST' and form.is_valid():
        x = form.save(commit=False)
        x.workshop = request.workshop
        x.save()
        return redirect('inventory:suppliers')
    return render(request, 'form.html', {'form': form, 'title': _('تعديل مورّد') if sup else _('مورّد جديد'),
                                         'delete_url': reverse('inventory:supplier_delete', args=[sup.pk]) if sup and has(request.user, 'suppliers.delete') else ''})


# ── purchase orders ─────────────────────────────────────────────────
@workshop_required
def po_list(request):
    pos = PurchaseOrder.objects.filter(workshop=request.workshop).select_related('supplier').prefetch_related('lines')
    low = Part.objects.filter(workshop=request.workshop, quantity__lte=F('min_quantity')).count()
    return render(request, 'inventory/po_list.html', {'pos': pos, 'low': low})


@workshop_required
@require_POST
def po_from_low(request):
    """One draft order per supplier for every low part that is not already on an open order."""
    ws = request.workshop
    on_order = set(PurchaseLine.objects.filter(po__workshop=ws, po__status__in=('draft', 'sent', 'partial'),
                                               received__lt=F('quantity')).values_list('part_id', flat=True))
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


@workshop_required
def po_detail(request, pk):
    po = get_object_or_404(PurchaseOrder.objects.select_related('supplier').prefetch_related('lines__part'), pk=pk, workshop=request.workshop)
    ws = request.workshop
    wa = ''
    if po.supplier and po.supplier.phone:
        lines = '\n'.join(f'- {l.part.name} × {l.quantity.normalize()}' for l in po.lines.all())
        wa = wa_url(po.supplier.phone, _('طلب شراء رقم {n} من {shop}:\n{lines}').format(n=po.number, shop=ws.name, lines=lines), ws.phone_country_code)
    return render(request, 'inventory/po_detail.html', {
        'po': po, 'wa': wa, 'parts': Part.objects.filter(workshop=ws), 'editable': po.status == 'draft' and has(request.user, 'po.manage'),
        'suppliers': Supplier.objects.filter(workshop=ws)})


@workshop_required
@require_POST
def po_update(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk, workshop=request.workshop)
    action = request.POST.get('action')
    require(request.user, 'po.receive' if action == 'receive' else 'po.manage')
    if action in ('send', 'receive') and po.supplier_id is None:   # goods without a supplier would enter stock owed to nobody
        messages.error(request, _('اختر المورّد واحفظ أمر الشراء أولاً. (الشراء النقدي بلا مورّد يسجَّل من «حركة مخزون».)'))
    elif action == 'save' and po.status == 'draft':
        for l in po.lines.all():
            if request.POST.get(f'remove_{l.pk}'):
                l.delete()
                continue
            try:
                typed = request.POST.get(f'cost_{l.pk}', l.unit_cost) if has(request.user, 'parts.cost') else l.unit_cost
                q, c = _decimal(request.POST.get(f'qty_{l.pk}', l.quantity)), _decimal(typed)
            except InvalidOperation:
                continue
            if q is None or c is None:
                messages.error(request, _('كمية أو سعر غير صحيح في «%(name)s».') % {'name': l.part.name})
            elif q > 0:
                l.quantity, l.unit_cost = q, c
                l.save(update_fields=['quantity', 'unit_cost'])
        sup = request.POST.get('supplier')
        po.supplier = Supplier.objects.filter(pk=sup or 0, workshop=request.workshop).first()
        po.note = request.POST.get('note', '')[:200]
        po.save()
    elif action == 'add' and po.status == 'draft':
        part = Part.objects.filter(pk=request.POST.get('part') or 0, workshop=request.workshop).first()
        qty = _decimal(request.POST.get('quantity', '1')) or Decimal('0')
        if part and qty > 0 and not po.lines.filter(part=part).exists():
            PurchaseLine.objects.create(po=po, part=part, quantity=qty, unit_cost=part.cost)
    elif action == 'send' and po.status == 'draft':
        po.status = 'sent'
        po.save(update_fields=['status'])
    elif action == 'cancel' and po.is_open:   # what already arrived stays in stock (and owed); only the rest is dropped
        po.status = 'cancelled'
        po.save(update_fields=['status'])
    elif action == 'receive' and po.is_open:
        got = 0
        with transaction.atomic():
            for l in po.lines.select_related('part'):
                raw = request.POST.get(f'recv_{l.pk}', '').strip()
                q = l.remaining if raw == '' else _decimal(raw)   # no figure typed = the rest of the line arrived
                if q is None:
                    continue
                q = min(q, l.remaining)   # never more than was ordered
                if q <= 0:
                    continue
                move_stock(l.part, q, 'receive', user=request.user, unit_cost=l.unit_cost, supplier=po.supplier, po=po)
                PurchaseLine.objects.filter(pk=l.pk).update(received=F('received') + q)   # no signals: one ledger sync below
                got += 1
            if got:
                po.status = 'partial' if po.lines.filter(received__lt=F('quantity')).exists() else 'received'
                po.received_at = timezone.now()
                po.save(update_fields=['status', 'received_at'])
        if got:
            audit(request, 'po_receive', f'PO #{po.number}', f'{got} lines · {po.status}')
            messages.success(request, _('تم استلام أمر الشراء وتحديث المخزن.') if po.status == 'received'
                             else _('استلام جزئي: سُجّل ما وصل وبقي الباقي مفتوحاً.'))
        else:
            messages.error(request, _('اكتب كمية مستلمة لبند واحد على الأقل.'))
    return redirect('inventory:po_detail', pk=po.pk)


@workshop_required
@require_POST
def part_delete(request, pk):
    obj = get_object_or_404(Part, pk=pk, workshop=request.workshop)
    title = str(obj.name)
    remove(obj)          # refuses (and changes nothing) when it has history
    audit(request, 'part_delete', title)
    messages.success(request, _('حُذف «%(n)s».') % {'n': title})
    return redirect('inventory:list')


@workshop_required
@require_POST
def supplier_delete(request, pk):
    obj = get_object_or_404(Supplier, pk=pk, workshop=request.workshop)
    title = str(obj.name)
    remove(obj)          # refuses (and changes nothing) when it has history
    audit(request, 'supplier_delete', title)
    messages.success(request, _('حُذف «%(n)s».') % {'n': title})
    return redirect('inventory:suppliers')
