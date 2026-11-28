from datetime import timedelta

from django.db.models import F, Sum, Count
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from apps.billing.models import Payment
from apps.customers.models import BookingRequest, Vehicle
from apps.inventory.models import Part
from apps.workorders.models import PIPELINE, WorkOrder
from .decorators import workshop_required


@workshop_required
def dashboard(request):
    ws = request.workshop
    orders = WorkOrder.objects.filter(workshop=ws)
    by_status = {r['status']: r['n'] for r in orders.values('status').annotate(n=Count('id'))}
    today = timezone.localdate()
    paid_today = None if request.user.role == 'technician' else Payment.objects.filter(
        invoice__workshop=ws, paid_at__date=today).aggregate(s=Sum('amount'))['s'] or 0
    labels = dict(WorkOrder.STATUSES)
    board = [(c, labels[c], orders.filter(status=c).count(),
              list(orders.filter(status=c).select_related('vehicle', 'customer')[:6])) for c in PIPELINE[:-1]]
    week = []
    if request.user.role != 'technician':
        amounts = []
        for i in range(6, -1, -1):
            day = today - timedelta(days=i)
            amt = Payment.objects.filter(invoice__workshop=ws, paid_at__date=day).aggregate(s=Sum('amount'))['s'] or 0
            amounts.append((day, amt))
        top = max([a for _, a in amounts] + [1])
        week = [(day, amt, int(amt * 100 / top)) for day, amt in amounts]
    staff = request.user.role in ('owner', 'advisor')
    return render(request, 'dashboard.html', {
        'board': board,
        'n_in_progress': next((b[2] for b in board if b[0] == 'in_progress'), 0),
        'n_ready': next((b[2] for b in board if b[0] == 'ready'), 0),
        'week': week,
        'active_count': sum(b[2] for b in board),
        'low_stock': Part.objects.filter(workshop=ws, quantity__lte=F('min_quantity')).count() if staff else None,
        'new_bookings': BookingRequest.objects.filter(workshop=ws, handled=False).count() if staff else None,
        'due_service': Vehicle.objects.filter(workshop=ws, next_service_date__lte=today + timedelta(days=30)).count() if staff else None,
        'paid_today': paid_today,
    })


from django import forms
from django.contrib import messages
from django.shortcuts import redirect

from .decorators import OWNER
from .models import Workshop


class WorkshopSettingsForm(forms.ModelForm):
    class Meta:
        model = Workshop
        fields = ('name', 'phone', 'address', 'tax_number', 'invoice_footer', 'logo', 'currency', 'timezone',
                  'phone_country_code', 'service_interval_km', 'service_interval_months')


@workshop_required(roles=OWNER)
def workshop_settings(request):
    """The owner edits only their own workshop (request.workshop) — never one chosen by id."""
    form = WorkshopSettingsForm(request.POST or None, request.FILES or None, instance=request.workshop)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'تم حفظ إعدادات الورشة.')
        return redirect('workshop_settings')
    main = ('name', 'phone', 'address', 'tax_number', 'invoice_footer', 'logo')
    region = ('currency', 'timezone', 'phone_country_code', 'service_interval_km', 'service_interval_months')
    return render(request, 'settings.html', {'form': form, 'main_fields': [form[n] for n in main],
                                             'region_fields': [form[n] for n in region]})


from django.db.models import Q
from django.http import JsonResponse

from apps.customers.models import Customer
from apps.workorders.models import WorkOrder as _Order
from .decorators import STAFF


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
        orders = (_Order.objects.filter(workshop=ws).filter(cond).select_related('vehicle', 'customer')
                  .order_by('-created_at')[:6])
        items = [{'title': f'#{o.number} · {o.vehicle.plate}', 'sub': f'{o.customer.name} · {o.get_status_display()}',
                  'url': reverse('orders:detail', args=[o.pk])} for o in orders]
        if items:
            groups.append({'label': 'أوامر الشغل', 'items': items})
        if request.user.role in STAFF:
            customers = Customer.objects.filter(workshop=ws).filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(vehicles__plate__icontains=q)).distinct()[:5]
            items = [{'title': c.name, 'sub': c.phone, 'url': reverse('customers:detail', args=[c.pk])} for c in customers]
            if items:
                groups.append({'label': 'العملاء', 'items': items})
    return JsonResponse({'groups': groups})
