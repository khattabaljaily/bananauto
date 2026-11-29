from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import STAFF, workshop_required
from .forms import PartForm
from .models import Part, StockMovement, move_stock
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
    form = PartForm(request.POST or None, instance=part)
    if request.method == 'POST' and form.is_valid():
        p = form.save(commit=False)
        p.workshop = request.workshop
        p.save()
        if p.quantity != before:  # a quantity typed into the edit form is still a stock change: keep the trail
            delta = p.quantity - before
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
        if part.is_low:
            messages.warning(request, _('تنبيه: كمية «%(name)s» منخفضة (%(q)s).') % {'name': part.name, 'q': part.quantity.normalize()})
    return redirect('inventory:list')


@workshop_required(roles=STAFF)
def part_history(request, pk):
    part = get_object_or_404(Part, pk=pk, workshop=request.workshop)
    moves = part.movements.select_related('order', 'user')[:200]
    return render(request, 'inventory/history.html', {'part': part, 'moves': moves})
