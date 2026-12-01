"""Technician screens: the follow-up log of an order and «my orders» for the phone."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _, gettext_lazy as _l
from django.views.decorators.http import require_POST

from apps.core import alerts
from apps.core.audit import log as audit
from apps.accounts.models import User
from apps.core.decorators import STAFF, workshop_required
from .forms import PhotoForm
from .models import OrderNote, OrderTechnician, WorkOrder, WorkOrderItem

MAX_NOTE = 1000
TECH = ('technician',)   # «my orders» is the technician's own screen; managers assign from the order page
# the one forward step a technician takes from the floor
NEXT_STEP = {'approved': ('in_progress', _l('ابدأ الإصلاح')), 'in_progress': ('ready', _l('الإصلاح مكتمل'))}


def _order(request, pk):
    """The order within this workshop; a technician only reaches the orders assigned to them."""
    qs = WorkOrder.objects.select_related('customer', 'vehicle').filter(workshop=request.workshop)
    if request.user.role == 'technician':
        qs = qs.filter(assignments__user=request.user)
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
    if not o.assignments.exists() and o.status not in ('delivered', 'cancelled'):
        OrderTechnician.objects.create(order=o, user=request.user)
        o.save(update_fields=['updated_at'])
        audit(request, 'order_take', f'#{o.number}', request.user.get_username())
    return back(request, o)


@workshop_required(roles=STAFF)
@require_POST
def assign(request, pk):
    """The manager / front desk adds a technician to an open order, with the part of the job that is theirs.
    Sending a technician who is already on the order changes that part."""
    o = _order(request, pk)
    raw = request.POST.get('technician', '')
    tech = technicians(request.workshop).filter(pk=raw).first() if raw.isdigit() else None
    if o.status in ('delivered', 'cancelled') or (raw and not tech):
        messages.error(request, _('لا يمكن تغيير الفني لهذا الأمر.'))
    elif not tech:
        messages.error(request, _('اختر الفني أولاً.'))
    else:
        task = request.POST.get('task', '').strip()[:60]
        row, created = OrderTechnician.objects.get_or_create(order=o, user=tech, defaults={'task': task})
        if not created and task:
            row.task = task
            row.save(update_fields=['task'])
        o.save(update_fields=['updated_at'])
        audit(request, 'order_assign', f'#{o.number}', f'{tech.display_name()} · {row.task}' if row.task else tech.display_name())
        messages.success(request, _('أُسند الأمر إلى «%(n)s».') % {'n': tech.display_name()})
    return redirect(reverse('orders:detail', args=[o.pk]) + '#team')


@workshop_required(roles=STAFF)
@require_POST
def unassign(request, pk, user_pk):
    """Take one technician off an open order; the labour lines that named them become shared again."""
    o = _order(request, pk)
    row = get_object_or_404(o.assignments.select_related('user'), user_id=user_pk)
    if o.status in ('delivered', 'cancelled'):
        messages.error(request, _('لا يمكن تغيير الفني لهذا الأمر.'))
    else:
        name = row.user.display_name()
        for item in WorkOrderItem.objects.filter(order=o, technician_id=user_pk):
            item.technician = None
            item.save(update_fields=['technician'])
        row.delete()
        o.save(update_fields=['updated_at'])
        audit(request, 'order_assign', f'#{o.number}', f'− {name}')
        messages.success(request, _('أُزيل «%(n)s» من الأمر.') % {'n': name})
    return redirect(reverse('orders:detail', args=[o.pk]) + '#team')


def technicians(workshop):
    return User.objects.filter(workshop=workshop, role='technician', is_active=True).order_by('first_name', 'username')


def team_context(order, user):
    """For the technician's screens: who else is on the car, and whether their own part is already finished."""
    team = list(order.assignments.all())
    me = next((a for a in team if a.user_id == user.pk), None)
    waiting = [a for a in team if not a.done_at and a.user_id != user.pk]
    return {'team': team, 'me': me, 'shared': len(team) > 1,
            'waiting_others': bool(order.status == 'in_progress' and me and me.done_at and waiting)}


@workshop_required(roles=TECH)
def mine(request):
    base = (WorkOrder.objects.filter(workshop=request.workshop).exclude(status__in=('delivered', 'cancelled'))
            .select_related('customer', 'vehicle', 'vehicle__plate_style', 'bay').prefetch_related('notes', 'assignments__user'))
    def decorate(qs):
        rows = []
        for o in qs[:40]:
            rows.append({'o': o, 'next': NEXT_STEP.get(o.status), 'last_note': next(iter(o.notes.all()), None),
                         **team_context(o, request.user)})
        return rows
    return render(request, 'workorders/mine.html', {
        'mine': decorate(base.filter(assignments__user=request.user)),
        'free': decorate(base.filter(assignments__isnull=True)),
        'photo_form': PhotoForm()})
