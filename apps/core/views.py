from datetime import timedelta

from django.db.models import Avg, F, Sum, Count
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.perms import has
from apps.billing.models import Invoice, Payment
from apps.customers.health import vehicles_due_for_service
from apps.customers.models import BookingRequest
from apps.inventory.models import Part
from apps.roadside.models import RoadsideRequest
from apps.workorders.models import PIPELINE, Bay, ServiceRating, WorkOrder, WorkOrderItem
from .dates import day_range
from .templatetags.bidi import ltr_isolate
from .decorators import workshop_required
from django.utils.translation import gettext as _


def _day(d):
    """[start, end] of one local day, for ``__range`` (end is exclusive by a microsecond)."""
    a, b = day_range(d)
    return a, b - timedelta(microseconds=1)


STAGE_COLORS = {'received': '#ffb81f', 'quoted': '#ff8a1a', 'approved': '#3b9bff', 'in_progress': '#8d6bff', 'ready': '#2ee08a'}
CAR_COLORS = ['#e9eef6', '#7c8da6', '#2a3a52', '#c4453b', '#2f7a58', '#c9a227']


def _smooth_path(points):
    """Cubic-bezier path through the given (x, y) points."""
    d = f'M{points[0][0]:.1f} {points[0][1]:.1f}'
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        mx = (x0 + x1) / 2
        d += f' C{mx:.1f} {y0:.1f} {mx:.1f} {y1:.1f} {x1:.1f} {y1:.1f}'
    return d


@workshop_required
def dashboard(request):
    ws = request.workshop
    may = lambda key: has(request.user, key)
    orders = WorkOrder.objects.filter(workshop=ws)
    if not has(request.user, 'orders.view'):
        orders = orders.none()
    if request.user.role == 'technician':
        orders = orders.filter(assignments__user=request.user)
    today = timezone.localdate()
    now = timezone.now()
    tech = request.user.role == 'technician'
    money = may('dashboard.money')
    paid_today = None if not money else Payment.objects.filter(
        invoice__workshop=ws, paid_at__range=_day(today)).aggregate(s=Sum('amount'))['s'] or 0
    labels = dict(WorkOrder.STATUSES)
    board = [(c, labels[c], orders.filter(status=c).count(),
              list(orders.filter(status=c).select_related('vehicle', 'customer')[:6])) for c in PIPELINE[:-1]]
    counts = {b[0]: b[2] for b in board}
    active = sum(counts.values())

    # ring chart: one arc per stage, sized by its share of the cars on the floor
    ring, offset = [], 0
    for i, (code, _label, n, _o) in enumerate(board):
        if n and active:
            share = n * 100 / active
            ring.append({'c': STAGE_COLORS[code], 'l': f'{max(share - 2.5, 1):.1f}', 'o': f'{-offset:.1f}', 's': i})
            offset += share
    legend = [{'code': c, 'label': l, 'n': n, 'c': STAGE_COLORS[c]} for c, l, n, _ in board]
    last = max([i for i, b in enumerate(board) if b[2]] + [0])
    flow_w = f'{last * 20}%'

    # live bays (read-only mirror of the floor board)
    on_floor = {o.bay_id: o for o in orders.exclude(status__in=('delivered', 'cancelled')).exclude(bay=None)
                .select_related('vehicle', 'customer')}
    bays = []
    for i, b in enumerate(Bay.objects.filter(workshop=ws)):
        o = on_floor.get(b.id)
        mins = int((now - o.started_at).total_seconds() // 60) if o and o.started_at else None
        bays.append({'bay': b, 'order': o, 'car': CAR_COLORS[i % len(CAR_COLORS)], 'k': i, 'd': f'{0.5 + i * 0.07:.2f}',
                     'color': STAGE_COLORS.get(o.status, '#fff') if o else '#fff',
                     'elapsed': f'{mins // 60}:{mins % 60:02d}' if mins is not None else ''})
    bays_busy = sum(1 for b in bays if b['order'])

    # revenue
    week, chart = [], None
    if money:
        amounts = []
        for i in range(6, -1, -1):
            day = today - timedelta(days=i)
            amt = Payment.objects.filter(invoice__workshop=ws, paid_at__range=_day(day)).aggregate(s=Sum('amount'))['s'] or 0
            amounts.append((day, amt))
        top = max([float(a) for _, a in amounts] + [1])
        week = [(day, amt, int(float(amt) * 100 / top)) for day, amt in amounts]
        pts = [(i * 700 / 6, 165 - float(a) * 150 / top) for i, (_, a) in enumerate(amounts)]
        line = _smooth_path(pts)
        total = sum(a for _, a in amounts)
        p0, p1 = day_range(today - timedelta(days=13), today - timedelta(days=6))
        prev = Payment.objects.filter(invoice__workshop=ws, paid_at__gte=p0, paid_at__lt=p1).aggregate(s=Sum('amount'))['s'] or 0
        growth = int((total - prev) * 100 / prev) if prev else None
        chart = {'line': line, 'area': f'{line} L700 180 L0 180Z', 'end': pts[-1], 'total': total, 'growth': growth,
                 'spark': _smooth_path([(x / 7, 5 + (y - 15) / 150 * 22) for x, y in pts]), 'empty': total == 0}

    # cars that overran the technician's own time estimate
    late = sum(1 for o in orders.filter(status='in_progress', started_at__isnull=False, estimated_minutes__isnull=False)
               if o.started_at + timedelta(minutes=o.estimated_minutes) < now)
    receivable = None
    if money:  # what customers owe: the sum of the balances that are positive (one customer's credit never hides another's debt)
        from apps.finance.models import Entry
        owed = Entry.objects.filter(workshop=ws, customer__isnull=False).values('customer').annotate(s=Sum('customer_amount'))
        receivable = sum((r['s'] for r in owed if r['s'] > 0), 0)
    rating = ServiceRating.objects.filter(workshop=ws).aggregate(a=Avg('stars'), n=Count('id')) if not tech else {'a': None, 'n': 0}
    rating_avg, rating_n = (round(rating['a'], 1) if rating['a'] else None), rating['n']
    return render(request, 'dashboard.html', {
        'board': board, 'ring': ring, 'legend': legend, 'flow_w': flow_w,
        'bays': bays, 'bays_busy': bays_busy,
        'n_in_progress': counts.get('in_progress', 0),
        'n_ready': counts.get('ready', 0),
        'week': week, 'chart': chart,
        'active_count': active,
        'low_stock': Part.objects.filter(workshop=ws, quantity__lte=F('min_quantity')).count() if may('parts.view') else None,
        'new_bookings': BookingRequest.objects.filter(workshop=ws, handled=False).count() if may('bookings.view') else None,
        'due_service': vehicles_due_for_service(ws).count() if may('messages.view') else None,
        'paid_today': paid_today, 'late': late, 'receivable': receivable,
        'sos_new': RoadsideRequest.objects.filter(workshop=ws, status='new').count() if may('sos.view') else 0,
        'rating_avg': rating_avg, 'rating_n': rating_n,
    })


from django import forms
from django.contrib import messages
from django.shortcuts import redirect

from .models import Workshop


class WorkshopSettingsForm(forms.ModelForm):
    class Meta:
        model = Workshop
        fields = ('name', 'phone', 'address', 'tax_number', 'invoice_footer', 'logo', 'currency', 'timezone',
                  'phone_country_code', 'service_interval_km', 'service_interval_months', 'emergency_phone',
                  'payment_instructions', 'queue_notifications')


@workshop_required
def workshop_settings(request):
    """The owner edits only their own workshop (request.workshop) — never one chosen by id."""
    form = WorkshopSettingsForm(request.POST or None, request.FILES or None, instance=request.workshop)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('تم حفظ إعدادات الورشة.'))
        return redirect('workshop_settings')
    main = ('name', 'phone', 'emergency_phone', 'address', 'tax_number', 'invoice_footer', 'payment_instructions', 'logo')
    region = ('currency', 'timezone', 'phone_country_code', 'service_interval_km', 'service_interval_months', 'queue_notifications')
    return render(request, 'settings.html', {'form': form, 'main_fields': [form[n] for n in main],
                                             'region_fields': [form[n] for n in region]})


from django.db.models import Q
from django.http import JsonResponse

from apps.customers.models import Customer
from apps.workorders.models import WorkOrder as _Order


@workshop_required
def search(request):
    """Global search (command palette): orders by number / plate / customer; staff also get customers and vehicles."""
    q = request.GET.get('q', '').strip()[:40]
    ws = request.workshop
    groups = []
    if q:
        cond = Q(vehicle__plate__icontains=q) | Q(customer__name__icontains=q) | Q(customer__phone__icontains=q)
        if q.isdigit():
            cond |= Q(number=int(q))
        mine = {'assignments__user': request.user} if request.user.role == 'technician' else {}
        orders = (_Order.objects.filter(workshop=ws, **mine).filter(cond).select_related('vehicle', 'customer')
                  .order_by('-created_at')[:6]) if has(request.user, 'orders.view') else []
        items = [{'title': f'#{o.number} · {o.vehicle.plate}', 'sub': o.get_status_display() if mine else f'{o.customer.name} · {o.get_status_display()}',
                  'url': reverse('orders:detail', args=[o.pk])} for o in orders]
        if items:
            groups.append({'label': _('أوامر الشغل'), 'items': items})
        if has(request.user, 'customers.view'):
            customers = Customer.objects.filter(workshop=ws).filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(vehicles__plate__icontains=q)).distinct()[:5]
            items = [{'title': c.name, 'sub': ltr_isolate(c.phone), 'url': reverse('customers:detail', args=[c.pk])} for c in customers]
            if items:
                groups.append({'label': _('العملاء'), 'items': items})
    return JsonResponse({'groups': groups})
