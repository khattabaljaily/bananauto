"""Technician screens: the follow-up log of an order and «my orders» for the phone."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _, gettext_lazy as _l
from django.views.decorators.http import require_POST

from apps.core import alerts
from apps.core.audit import log as audit
from apps.accounts.models import User
from apps.core.decorators import STAFF, workshop_required
from .forms import PhotoForm
from .models import OrderNote, WorkOrder

MAX_NOTE = 1000
TECH = ('technician',)   # «my orders» is the technician's own screen; managers assign from the order page
# the one forward step a technician takes from the floor
NEXT_STEP = {'approved': ('in_progress', _l('ابدأ الإصلاح')), 'in_progress': ('ready', _l('الإصلاح مكتمل'))}


def _order(request, pk):
    """The order within this workshop; a technician only reaches the orders assigned to them."""
    qs = WorkOrder.objects.select_related('customer', 'vehicle').filter(workshop=request.workshop)
    if request.user.role == 'technician':
        qs = qs.filter(technician=request.user)
    return get_object_or_404(qs, pk=pk)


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
        alerts.on_note(OrderNote.objects.create(order=o, user=request.user, text=text))
        audit(request, 'order_note', f'#{o.number}', text[:80])
        messages.success(request, _('تمت إضافة الملاحظة.'))
    return back(request, o)


@workshop_required(roles=TECH)
@require_POST
def take(request, pk):
    """The technician picks up an unassigned job."""
    o = get_object_or_404(WorkOrder, pk=pk, workshop=request.workshop)
    if o.technician_id is None and o.status not in ('delivered', 'cancelled'):
        o.technician = request.user
        o.save(update_fields=['technician', 'updated_at'])
        audit(request, 'order_take', f'#{o.number}', request.user.get_username())
    return back(request, o)


@workshop_required(roles=STAFF)
@require_POST
def assign(request, pk):
    """The manager / front desk gives an open order to a technician (or takes it back)."""
    o = _order(request, pk)
    raw = request.POST.get('technician', '')
    tech = technicians(request.workshop).filter(pk=raw).first() if raw.isdigit() else None
    if o.status in ('delivered', 'cancelled') or (raw and not tech):
        messages.error(request, _('لا يمكن تغيير الفني لهذا الأمر.'))
    elif o.technician_id != (tech.pk if tech else None):
        o.technician = tech
        o.save(update_fields=['technician', 'updated_at'])
        audit(request, 'order_assign', f'#{o.number}', tech.display_name() if tech else '—')
        messages.success(request, _('أُسند الأمر إلى «%(n)s».') % {'n': tech.display_name()} if tech else _('أُزيل الفني من الأمر.'))
    return redirect('orders:detail', pk=o.pk)


def technicians(workshop):
    return User.objects.filter(workshop=workshop, role='technician', is_active=True).order_by('first_name', 'username')


@workshop_required(roles=TECH)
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
