"""Technician screens: the follow-up log of an order and «my orders» for the phone."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _, gettext_lazy as _l
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.decorators import workshop_required
from .forms import PhotoForm
from .models import OrderNote, WorkOrder

MAX_NOTE = 1000
# the one forward step a technician takes from the floor
NEXT_STEP = {'approved': ('in_progress', _l('ابدأ الإصلاح')), 'in_progress': ('ready', _l('الإصلاح مكتمل'))}


def _order(request, pk):
    return get_object_or_404(WorkOrder.objects.select_related('customer', 'vehicle'), pk=pk, workshop=request.workshop)


def back(request, order):
    """Where a form sent from «my orders» returns to; everything else returns to the order."""
    if request.POST.get('next') == 'mine':
        return redirect('orders:mine')
    return redirect('orders:detail', pk=order.pk)


@workshop_required
@require_POST
def note_add(request, pk):
    o = _order(request, pk)
    text = request.POST.get('text', '').strip()[:MAX_NOTE]
    if not text:
        messages.error(request, _('اكتب الملاحظة أولاً.'))
    elif o.status == 'cancelled':
        messages.error(request, _('الأمر ملغي.'))
    else:
        OrderNote.objects.create(order=o, user=request.user, text=text)
        audit(request, 'order_note', f'#{o.number}', text[:80])
        messages.success(request, _('تمت إضافة الملاحظة.'))
    return back(request, o)


@workshop_required
@require_POST
def take(request, pk):
    """The technician picks up an unassigned job."""
    o = _order(request, pk)
    if o.technician_id is None and o.status not in ('delivered', 'cancelled'):
        o.technician = request.user
        o.save(update_fields=['technician', 'updated_at'])
        audit(request, 'order_take', f'#{o.number}', request.user.get_username())
    return back(request, o)


@workshop_required
def mine(request):
    base = (WorkOrder.objects.filter(workshop=request.workshop).exclude(status__in=('delivered', 'cancelled'))
            .select_related('customer', 'vehicle', 'vehicle__plate_style', 'bay').prefetch_related('notes'))
    def decorate(qs):
        rows = []
        for o in qs[:40]:
            step = NEXT_STEP.get(o.status)
            rows.append({'o': o, 'next': step, 'last_note': next(iter(o.notes.all()), None)})
        return rows
    return render(request, 'workorders/mine.html', {
        'mine': decorate(base.filter(technician=request.user)),
        'free': decorate(base.filter(technician__isnull=True)),
        'photo_form': PhotoForm()})
