from decimal import Decimal

from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render

import io
from datetime import date, timedelta

import qrcode
import qrcode.image.svg
from django.contrib import messages
from django.http import Http404, JsonResponse
from django.views.decorators.http import require_POST

from django.urls import reverse
from django.utils import timezone

from django.core.exceptions import PermissionDenied
from apps.core.decorators import OWNER, STAFF, workshop_required
from apps.core.numbers import number, whole
from . import matching
from .forms import CustomerForm, VehicleForm
from apps.core.templatetags.wa import wa_url
from apps.core.wamsg import booking_text, reminder_text
from apps.core import customer_lang
from apps.core.customer_lang import customer_page
from .lang import by_vehicle_token
from apps.workorders.warranty import active_warranties
from .health import SERVICE_KM_MARGIN, vehicle_health, vehicles_due_for_service
from .models import BookingRequest, Customer, PackagePurchase, ServicePackage, Vehicle
from apps.core.audit import log as audit
from apps.core.removal import remove
from django.utils.translation import gettext as _


@workshop_required(roles=STAFF)
def customer_list(request):
    q = request.GET.get('q', '').strip()
    customers = Customer.objects.filter(workshop=request.workshop)
    if q:
        customers = customers.filter(
            Q(name__icontains=q) | Q(phone__icontains=q) | Q(qid__icontains=q) | Q(vehicles__plate__icontains=q)).distinct()
    return render(request, 'customers/list.html', {'customers': customers, 'q': q})


@workshop_required(roles=STAFF)
def customer_suggest(request):
    """Registered customers matching the name, phone or QID being typed, with their cars."""
    rows = matching.suggest(request.workshop, request.GET.get('q', ''))
    return JsonResponse({'results': [{
        'id': c.pk, 'name': c.name, 'phone': c.phone, 'qid': c.qid, 'language': c.language,
        'url': reverse('customers:detail', args=[c.pk]),
        'vehicles': [{'plate': v.plate, 'car': f'{v.make} {v.model}'.strip()} for v in c.vehicles.all()]} for c in rows]})


@workshop_required(roles=STAFF)
def customer_create(request):
    form = CustomerForm(request.POST or None, workshop=request.workshop)
    if request.method == 'POST' and form.is_valid():
        c = form.save(commit=False)
        c.workshop = request.workshop
        c.save()
        return redirect('customers:detail', pk=c.pk)
    return render(request, 'form.html', {'form': form, 'title': _('عميل جديد'), 'suggest_url': reverse('customers:suggest')})


@workshop_required(roles=STAFF)
def customer_detail(request, pk):
    c = get_object_or_404(Customer, pk=pk, workshop=request.workshop)
    return render(request, 'customers/detail.html', {
        'customer': c,
        'vehicles': c.vehicles.select_related('plate_style'), 'today': timezone.localdate(),
        'orders': c.orders.select_related('vehicle')[:20],
    })


@workshop_required(roles=STAFF)
def vehicle_create(request, customer_pk):
    c = get_object_or_404(Customer, pk=customer_pk, workshop=request.workshop)
    form = VehicleForm(request.POST or None, workshop=request.workshop)
    if request.method == 'POST' and form.is_valid():
        v = form.save(commit=False)
        v.workshop, v.customer = request.workshop, c
        v.save()
        return redirect('customers:detail', pk=c.pk)
    return render(request, 'form.html', {'form': form, 'title': _('سيارة جديدة — %(name)s') % {'name': c.name}})


@workshop_required(roles=STAFF)
def vehicle_edit(request, pk):
    v = get_object_or_404(Vehicle.objects.select_related('customer'), pk=pk, workshop=request.workshop)
    form = VehicleForm(request.POST or None, instance=v, workshop=request.workshop)
    if request.method == 'POST' and form.is_valid():
        changed = ', '.join(form.changed_data)
        form.save()
        if changed:
            audit(request, 'vehicle_edit', v.plate, changed)
        messages.success(request, _('تم حفظ بيانات السيارة.'))
        return redirect('customers:vehicle_detail', pk=v.pk)
    return render(request, 'form.html', {'form': form, 'title': _('تعديل السيارة — %(name)s') % {'name': v.customer.name},
                                         'delete_url': reverse('customers:vehicle_delete', args=[v.pk]) if request.user.role == 'owner' else ''})


@workshop_required(roles=STAFF)
def customer_edit(request, pk):
    c = get_object_or_404(Customer, pk=pk, workshop=request.workshop)
    form = CustomerForm(request.POST or None, instance=c, workshop=request.workshop)
    if request.method == 'POST' and form.is_valid():
        changed = ', '.join(form.changed_data)
        form.save()
        if changed:
            audit(request, 'customer_edit', c.name, changed)
        messages.success(request, _('تم حفظ بيانات العميل.'))
        return redirect('customers:detail', pk=c.pk)
    return render(request, 'form.html', {'form': form, 'title': _('تعديل العميل — %(name)s') % {'name': c.name},
                                         'delete_url': reverse('customers:customer_delete', args=[c.pk]) if request.user.role == 'owner' else ''})


@workshop_required(roles=STAFF)
def vehicle_detail(request, pk):
    """Internal service history of one car: every visit with its parts, spend, mileage and the next service due."""
    v = get_object_or_404(Vehicle.objects.select_related('customer', 'plate_style'), pk=pk, workshop=request.workshop)
    orders = list(v.orders.exclude(status='cancelled')
                  .prefetch_related('items__part', 'invoice__payments', 'assignments__user'))
    spent = sum((o.invoice.total for o in orders if hasattr(o, 'invoice')), Decimal('0'))
    odos = [o.odometer for o in orders if o.odometer]
    parts = {}
    for o in orders:
        for i in o.billable_items:
            if i.kind == 'part':
                parts[i.description] = parts.get(i.description, 0) + i.quantity
    score, label, reasons = vehicle_health(v)
    return render(request, 'customers/vehicle.html', {
        'v': v, 'orders': orders, 'spent': spent, 'visits': len(orders), 'last_km': max(odos) if odos else None,
        'top_parts': sorted(parts.items(), key=lambda kv: -kv[1])[:6], 'score': score, 'label': label,
        'reasons': reasons, 'today': timezone.localdate()})


@workshop_required(roles=STAFF)
def reminders(request):
    """Cars whose next service is due by date (within 30 days / overdue) or by mileage (within the km margin)."""
    today = timezone.localdate()
    vehicles = (vehicles_due_for_service(request.workshop).select_related('customer', 'plate_style')
                .order_by(F('next_service_date').asc(nulls_last=True)))
    rows = [{'v': v, 'overdue': bool(v.next_service_date and v.next_service_date < today),
             'by_km': bool(v.next_service_km and v.last_km and v.last_km >= v.next_service_km - SERVICE_KM_MARGIN)}
            for v in vehicles]
    return render(request, 'customers/reminders.html', {'rows': rows, 'today': today})


@workshop_required(roles=STAFF)
@require_POST
def reminder_send(request, pk):
    """Record that a reminder was sent, then hand over to WhatsApp with the message prefilled."""
    v = get_object_or_404(Vehicle.objects.select_related('customer'), pk=pk, workshop=request.workshop)
    v.reminded_at = timezone.now()
    v.save(update_fields=['reminded_at'])
    shop = request.workshop
    return redirect(wa_url(v.customer.phone, reminder_text(v.customer.name, v.plate, shop.name,
                                                           lang=customer_lang.of(v.customer)), shop.phone_country_code))


def _mrz(v):
    """Decorative machine-readable strip for the passport page: two 36-character lines, Latin letters and digits only."""
    def clean(x):
        return ''.join(ch for ch in str(x or '').upper() if ch.isascii() and ch.isalnum())
    l1 = f"V<{clean(v.plate)}<<{clean(v.make)}<{clean(v.model)}".ljust(36, '<')[:36]
    l2 = f"{v.pk:08d}<{clean(v.year)}<{clean(v.color)}".ljust(36, '<')[:36]
    return [l1, l2]


@customer_page(by_vehicle_token)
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
        'booked': request.GET.get('booked'), 'today': today, 'warranties': active_warranties(v),
        'mrz': _mrz(v), 'dash': round(score * 3.14159 * 2 * 52 / 100, 1), 'circ': round(3.14159 * 2 * 52, 1)})


@workshop_required(roles=STAFF)
def sticker(request, pk):
    v = get_object_or_404(Vehicle.objects.select_related('customer'), pk=pk, workshop=request.workshop)
    url = request.build_absolute_uri(f'/v/{v.token}/')
    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
    return render(request, 'customers/sticker.html', {'v': v, 'qr_svg': buf.getvalue().decode(), 'url': url})


@workshop_required(roles=STAFF)
def bookings(request):
    items = list(BookingRequest.objects.filter(workshop=request.workshop).select_related('vehicle__customer', 'vehicle__plate_style')[:100])
    cc = request.workshop.phone_country_code
    for b in items:  # prefilled confirmation link, in the customer's language
        b.wa = wa_url(b.vehicle.customer.phone, booking_text(b.vehicle.plate, b.preferred_date.isoformat(),
                                              lang=customer_lang.of(b.vehicle.customer)), cc)
    return render(request, 'customers/bookings.html', {'items': items})


@workshop_required(roles=STAFF)
@require_POST
def booking_done(request, pk):
    b = get_object_or_404(BookingRequest, pk=pk, workshop=request.workshop)
    b.handled = True
    b.save(update_fields=['handled'])
    return redirect('customers:bookings')


# ── prepaid service packages ────────────────────────────────────────
@workshop_required(roles=STAFF)
def packages(request):
    ws = request.workshop
    if request.method == 'POST':
        if request.user.role != 'owner':
            raise PermissionDenied
        price = number(request.POST.get('price'))
        sessions, days = whole(request.POST.get('sessions'), minimum=1, maximum=100), whole(request.POST.get('valid_days', '365'), minimum=1, maximum=3650)
        name = request.POST.get('name', '').strip()[:120]
        if name and price is not None and sessions and days:
            pkg = ServicePackage.objects.create(workshop=ws, name=name, description=request.POST.get('description', '')[:250],
                                                price=price, sessions=sessions, valid_days=days)
            audit(request, 'package_create', pkg.name, f'{sessions} x {price}')
            return redirect('customers:packages')
        messages.error(request, _('أكمل اسم الباقة والسعر وعدد الزيارات.'))
    return render(request, 'customers/packages.html', {
        'packages': ServicePackage.objects.filter(workshop=ws),
        'sales': PackagePurchase.objects.filter(workshop=ws).select_related('customer', 'package')[:200],
        'customers': Customer.objects.filter(workshop=ws), 'today': timezone.localdate()})


@workshop_required(roles=STAFF)
@require_POST
def package_sell(request):
    ws = request.workshop
    pkg = ServicePackage.objects.filter(pk=request.POST.get('package') or 0, workshop=ws, is_active=True).first()
    cust = Customer.objects.filter(pk=request.POST.get('customer') or 0, workshop=ws).first()
    if not (pkg and cust):
        messages.error(request, _('اختر العميل والباقة.'))
        return redirect('customers:packages')
    paid = pkg.price
    typed = request.POST.get('price', '').strip()
    if typed and request.user.role == 'owner':
        paid = number(typed)
        if paid is None:
            messages.error(request, _('اكتب مبلغاً صحيحاً.'))
            return redirect('customers:packages')
    buy = PackagePurchase.objects.create(workshop=ws, customer=cust, package=pkg, remaining=pkg.sessions, price_paid=paid,
                                         expires_on=timezone.localdate() + timedelta(days=pkg.valid_days))
    audit(request, 'package_sell', f'{cust.name}', f'{pkg.name} @ {buy.price_paid}')
    messages.success(request, _('تم بيع الباقة للعميل.'))
    return redirect('customers:packages')


@workshop_required(roles=OWNER)
@require_POST
def package_cancel(request, pk):
    """Undo a package sale made by mistake: only while none of its visits was used. The money goes back in the
    accounts as a reversal (the original entry stays on the statements)."""
    buy = get_object_or_404(PackagePurchase.objects.select_related('customer', 'package'), pk=pk, workshop=request.workshop)
    if buy.uses.exists() or buy.remaining != buy.package.sessions:
        messages.error(request, _('لا يمكن إلغاء باقة استُخدمت بعض زياراتها.'))
        return redirect('customers:packages')
    audit(request, 'package_cancel', buy.customer.name, f'{buy.package.name} @ {buy.price_paid}')
    buy.delete()
    messages.success(request, _('أُلغي بيع الباقة وسُجّل قيد عكسي في الحسابات.'))
    return redirect('customers:packages')


@workshop_required(roles=OWNER)
@require_POST
def package_toggle(request, pk):
    pkg = get_object_or_404(ServicePackage, pk=pk, workshop=request.workshop)
    pkg.is_active = not pkg.is_active
    pkg.save(update_fields=['is_active'])
    return redirect('customers:packages')


@workshop_required(roles=OWNER)
@require_POST
def customer_delete(request, pk):
    obj = get_object_or_404(Customer, pk=pk, workshop=request.workshop)
    title = str(obj.name)
    remove(obj)          # refuses (and changes nothing) when it has history
    audit(request, 'customer_delete', title)
    messages.success(request, _('حُذف «%(n)s».') % {'n': title})
    return redirect('customers:list')


@workshop_required(roles=OWNER)
@require_POST
def vehicle_delete(request, pk):
    obj = get_object_or_404(Vehicle, pk=pk, workshop=request.workshop)
    title = str(obj.plate)
    remove(obj)          # refuses (and changes nothing) when it has history
    audit(request, 'vehicle_delete', title)
    messages.success(request, _('حُذف «%(n)s».') % {'n': title})
    return redirect('customers:list')
