from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

import io
from datetime import date, timedelta

import qrcode
import qrcode.image.svg
from django.contrib import messages
from django.http import Http404
from django.views.decorators.http import require_POST

from django.utils import timezone

from apps.core.decorators import STAFF, workshop_required
from .forms import CustomerForm, VehicleForm
from .health import vehicle_health
from .models import BookingRequest, Customer, Vehicle
from django.utils.translation import gettext as _


@workshop_required(roles=STAFF)
def customer_list(request):
    q = request.GET.get('q', '').strip()
    customers = Customer.objects.filter(workshop=request.workshop)
    if q:
        customers = customers.filter(
            Q(name__icontains=q) | Q(phone__icontains=q) | Q(vehicles__plate__icontains=q)).distinct()
    return render(request, 'customers/list.html', {'customers': customers, 'q': q})


@workshop_required(roles=STAFF)
def customer_create(request):
    form = CustomerForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        c = form.save(commit=False)
        c.workshop = request.workshop
        c.save()
        return redirect('customers:detail', pk=c.pk)
    return render(request, 'form.html', {'form': form, 'title': _('عميل جديد')})


@workshop_required(roles=STAFF)
def customer_detail(request, pk):
    c = get_object_or_404(Customer, pk=pk, workshop=request.workshop)
    return render(request, 'customers/detail.html', {
        'customer': c,
        'vehicles': c.vehicles.all(),
        'orders': c.orders.select_related('vehicle')[:20],
    })


@workshop_required(roles=STAFF)
def vehicle_create(request, customer_pk):
    c = get_object_or_404(Customer, pk=customer_pk, workshop=request.workshop)
    form = VehicleForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        v = form.save(commit=False)
        v.workshop, v.customer = request.workshop, c
        v.save()
        return redirect('customers:detail', pk=c.pk)
    return render(request, 'form.html', {'form': form, 'title': _('سيارة جديدة — %(name)s') % {'name': c.name}})


@workshop_required(roles=STAFF)
def reminders(request):
    """Vehicles whose next service is due (by date or km) within 30 days, or already overdue."""
    horizon = timezone.localdate() + timedelta(days=30)
    vehicles = (Vehicle.objects.filter(workshop=request.workshop, next_service_date__isnull=False,
                                       next_service_date__lte=horizon)
                .select_related('customer').order_by('next_service_date'))
    return render(request, 'customers/reminders.html', {'vehicles': vehicles, 'today': timezone.localdate()})


def passport(request, token):
    """Public digital car passport (opened from the QR sticker): history, health score, next service, booking."""
    v = get_object_or_404(Vehicle.objects.select_related('customer', 'workshop'), token=token)
    today = timezone.localdate()
    if request.method == 'POST':
        try:
            when = date.fromisoformat(request.POST.get('preferred_date', ''))
        except ValueError:
            when = None
        if when and when >= today:
            BookingRequest.objects.create(workshop=v.workshop, vehicle=v, preferred_date=when,
                                          note=request.POST.get('note', '')[:300])
            return redirect(f'{request.path}?booked=1')
    score, label, reasons = vehicle_health(v)
    history = (v.orders.filter(status='delivered').order_by('-created_at').prefetch_related('items')[:8])
    return render(request, 'customers/passport.html', {
        'v': v, 'ws': v.workshop, 'score': score, 'label': label, 'reasons': reasons, 'history': history,
        'booked': request.GET.get('booked'), 'today': today,
        'dash': round(score * 3.14159 * 2 * 52 / 100, 1), 'circ': round(3.14159 * 2 * 52, 1)})


@workshop_required(roles=STAFF)
def sticker(request, pk):
    v = get_object_or_404(Vehicle.objects.select_related('customer'), pk=pk, workshop=request.workshop)
    url = request.build_absolute_uri(f'/v/{v.token}/')
    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
    return render(request, 'customers/sticker.html', {'v': v, 'qr_svg': buf.getvalue().decode(), 'url': url})


@workshop_required(roles=STAFF)
def bookings(request):
    items = BookingRequest.objects.filter(workshop=request.workshop).select_related('vehicle__customer')[:100]
    return render(request, 'customers/bookings.html', {'items': items})


@workshop_required(roles=STAFF)
@require_POST
def booking_done(request, pk):
    b = get_object_or_404(BookingRequest, pk=pk, workshop=request.workshop)
    b.handled = True
    b.save(update_fields=['handled'])
    return redirect('customers:bookings')
