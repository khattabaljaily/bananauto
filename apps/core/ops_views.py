"""Outbox, expenses, activity log, data export and the PWA files."""
import csv
import io
import zipfile
from datetime import date

from django.contrib import messages
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language_bidi, gettext as _
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.cache import never_cache

from apps.finance.models import Cashbox
from apps.finance.services import ensure_cashboxes

from .audit import log as audit
from .decorators import OWNER, STAFF, workshop_required
from .models import ActivityLog, Expense, Notification
from .templatetags.wa import wa_url


# ── outbox ──────────────────────────────────────────────────────────
@workshop_required(roles=STAFF)
def notifications(request):
    items = list(Notification.objects.filter(workshop=request.workshop).select_related('order')[:300])
    cc = request.workshop.phone_country_code
    for n in items:
        n.wa = wa_url(n.phone, n.text, cc)
    return render(request, 'core/notifications.html', {'items': items, 'pending': sum(1 for n in items if n.status == 'pending')})


@workshop_required(roles=STAFF)
@require_POST
def notification_send(request, pk):
    """Mark as sent and hand over to WhatsApp with the text prefilled."""
    n = get_object_or_404(Notification, pk=pk, workshop=request.workshop)
    n.status, n.sent_at = 'sent', timezone.now()
    n.save(update_fields=['status', 'sent_at'])
    audit(request, 'notification_sent', n.kind, n.phone)
    return redirect(wa_url(n.phone, n.text, request.workshop.phone_country_code))


@workshop_required(roles=STAFF)
@require_POST
def notification_skip(request, pk):
    n = get_object_or_404(Notification, pk=pk, workshop=request.workshop)
    n.status = 'skipped'
    n.save(update_fields=['status'])
    return redirect('notifications')


# ── expenses ────────────────────────────────────────────────────────
def month_start(request):
    try:
        y, m = map(int, request.GET.get('month', '').split('-'))
        return date(y, m, 1)
    except ValueError:
        t = timezone.localdate()
        return date(t.year, t.month, 1)


@workshop_required(roles=OWNER)
def expenses(request):
    start = month_start(request)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    ensure_cashboxes(request.workshop.pk)
    qs = Expense.objects.filter(workshop=request.workshop, date__gte=start, date__lt=end).select_related('cashbox')
    if request.method == 'POST':
        try:
            amount = float(request.POST.get('amount', ''))
            when = date.fromisoformat(request.POST.get('date', ''))
        except ValueError:
            amount, when = 0, None
        cat = request.POST.get('category')
        box = Cashbox.objects.filter(pk=request.POST.get('cashbox') or 0, workshop=request.workshop, is_active=True).first()
        if amount > 0 and when and cat in dict(Expense.CATEGORIES):
            e = Expense.objects.create(workshop=request.workshop, category=cat, amount=amount, date=when, cashbox=box,
                                       note=request.POST.get('note', '')[:200], created_by=request.user)
            audit(request, 'expense_add', e.get_category_display(), e.amount)
            return redirect(f"{reverse('expenses')}?month={when:%Y-%m}")
        messages.error(request, _('اكتب مبلغاً صحيحاً وتاريخاً وبنداً.'))
    return render(request, 'core/expenses.html', {
        'items': qs, 'month': start, 'total': qs.aggregate(s=Sum('amount'))['s'] or 0,
        'categories': Expense.CATEGORIES, 'today': timezone.localdate(),
        'boxes': Cashbox.objects.filter(workshop=request.workshop, is_active=True)})


@workshop_required(roles=OWNER)
@require_POST
def expense_delete(request, pk):
    e = get_object_or_404(Expense, pk=pk, workshop=request.workshop)
    audit(request, 'expense_delete', e.get_category_display(), e.amount)
    month = f'{e.date:%Y-%m}'
    e.delete()
    return redirect(f"{reverse('expenses')}?month={month}")


# ── activity log ────────────────────────────────────────────────────
@workshop_required(roles=OWNER)
def activity(request):
    return render(request, 'core/activity.html', {'items': ActivityLog.objects.filter(workshop=request.workshop).select_related('user')[:500]})


# ── export the workshop's own data (CSV in a zip, opens in Excel) ────
def _csv(rows, header):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode('utf-8-sig')  # BOM so Excel reads Arabic correctly


@workshop_required(roles=OWNER)
def export_data(request):
    from apps.billing.models import Invoice, Payment
    from apps.customers.models import Customer, Vehicle
    from apps.inventory.models import Part
    from apps.workorders.models import WorkOrder, WorkOrderItem
    ws = request.workshop
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('customers.csv', _csv(((c.pk, c.name, c.phone, c.notes, c.created_at.date()) for c in Customer.objects.filter(workshop=ws)),
                                         ['id', 'name', 'phone', 'notes', 'created']))
        z.writestr('vehicles.csv', _csv(((v.pk, v.customer_id, v.plate, v.make, v.model, v.year, v.color, v.vin, v.next_service_date, v.next_service_km)
                                         for v in Vehicle.objects.filter(workshop=ws)),
                                        ['id', 'customer_id', 'plate', 'make', 'model', 'year', 'color', 'vin', 'next_service_date', 'next_service_km']))
        z.writestr('work_orders.csv', _csv(((o.number, o.customer_id, o.vehicle_id, o.status, o.odometer, o.complaint, o.created_at.date(), o.delivered_at and o.delivered_at.date())
                                            for o in WorkOrder.objects.filter(workshop=ws)),
                                           ['number', 'customer_id', 'vehicle_id', 'status', 'odometer', 'complaint', 'created', 'delivered']))
        z.writestr('order_items.csv', _csv(((i.order.number, i.kind, i.description, i.quantity, i.unit_price, i.unit_cost, i.approval, i.warranty_days)
                                            for i in WorkOrderItem.objects.filter(order__workshop=ws).select_related('order')),
                                           ['order', 'kind', 'description', 'quantity', 'unit_price', 'unit_cost', 'approval', 'warranty_days']))
        z.writestr('invoices.csv', _csv(((i.number, i.order.number, i.issued_at.date(), i.discount, i.total, i.paid)
                                         for i in Invoice.objects.filter(workshop=ws).select_related('order').prefetch_related('payments', 'order__items')),
                                        ['number', 'order', 'issued', 'discount', 'total', 'paid']))
        z.writestr('payments.csv', _csv(((p.invoice.number, p.amount, p.method, p.paid_at.date())
                                         for p in Payment.objects.filter(invoice__workshop=ws).select_related('invoice')),
                                        ['invoice', 'amount', 'method', 'paid']))
        z.writestr('parts.csv', _csv(((p.sku, p.name, p.quantity, p.min_quantity, p.cost, p.price) for p in Part.objects.filter(workshop=ws)),
                                     ['sku', 'name', 'quantity', 'min_quantity', 'cost', 'price']))
        z.writestr('expenses.csv', _csv(((e.date, e.get_category_display(), e.amount, e.note) for e in Expense.objects.filter(workshop=ws)),
                                        ['date', 'category', 'amount', 'note']))
    audit(request, 'export_data', ws.name)
    resp = HttpResponse(out.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="banan-auto-{timezone.localdate():%Y%m%d}.zip"'
    return resp


# ── PWA ─────────────────────────────────────────────────────────────
@require_GET
def manifest(request):
    return JsonResponse({
        'name': _('بنان أوتو — إدارة الورشة'), 'short_name': _('بنان أوتو'), 'start_url': '/', 'scope': '/',
        'display': 'standalone', 'background_color': '#060b12', 'theme_color': '#060b12',
        'lang': request.LANGUAGE_CODE, 'dir': 'rtl' if get_language_bidi() else 'ltr',
        'icons': [{'src': static('img/icon-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any maskable'},
                  {'src': static('img/icon-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any maskable'}],
        'shortcuts': [{'name': _('استقبال سيارة'), 'url': reverse('orders:quick')}, {'name': _('أوامر الشغل'), 'url': reverse('orders:list')}],
    }, content_type='application/manifest+json')


@never_cache
@require_GET
def service_worker(request):
    """Served from the site root so it controls every page. Caches only static files and two shells, never customer data."""
    body = render(request, 'core/sw.js', {'version': '1', 'quick_url': reverse('orders:quick'), 'offline_url': reverse('offline')}).content
    resp = HttpResponse(body, content_type='application/javascript')
    resp['Service-Worker-Allowed'] = '/'
    return resp


@require_GET
def offline(request):
    return render(request, 'core/offline.html')
