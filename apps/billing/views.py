from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import io

import qrcode
import qrcode.image.svg

from apps.core.audit import log as audit
from apps.core.decorators import OWNER, STAFF, workshop_required
from apps.workorders.models import WorkOrder
from .forms import PaymentForm
from .models import Invoice, Payment
from django.utils import translation
from django.utils.html import format_html
from django.utils.translation import gettext as _, gettext_noop

# printed-invoice captions; msgids are Arabic. Spelled ``gettext_noop`` (not an alias) so makemessages extracts them.
INVOICE_LABELS = {
    'invoice': gettext_noop('فاتورة'), 'date': gettext_noop('التاريخ'), 'customer': gettext_noop('العميل'),
    'vehicle': gettext_noop('السيارة'), 'plate': gettext_noop('اللوحة'), 'item': gettext_noop('البند'),
    'qty': gettext_noop('الكمية'), 'price': gettext_noop('السعر'), 'amount': gettext_noop('الإجمالي'),
    'subtotal': gettext_noop('الإجمالي الفرعي'), 'discount': gettext_noop('الخصم'), 'total': gettext_noop('الإجمالي'),
    'paid': gettext_noop('المدفوع'), 'balance': gettext_noop('المتبقي'), 'tax': gettext_noop('الرقم الضريبي:'),
    'scan': gettext_noop('امسح الرمز للتحقق من صحة الفاتورة'), 'pay': gettext_noop('طريقة الدفع'),
    'payments': gettext_noop('الدفعات'), 'order': gettext_noop('أمر شغل'), 'method': gettext_noop('الطريقة'),
    'vin': gettext_noop('رقم الشاسيه'), 'odometer': gettext_noop('قراءة العداد (كم)'),
    'st_paid': gettext_noop('مدفوعة'), 'st_partial': gettext_noop('مدفوعة جزئياً'),
    'st_unpaid': gettext_noop('غير مدفوعة'), 'thanks': gettext_noop('شكراً لثقتكم'),
}


def _en(msgid):
    with translation.override('en'):
        return translation.gettext(msgid)


def _labels(mode):
    """Caption per key in 'ar', 'en', or both (Arabic first, English in a smaller ``<i>`` the sheet styles)."""
    out = {}
    for k, msgid in INVOICE_LABELS.items():
        en = _en(msgid)
        out[k] = msgid if mode == 'ar' else en if mode == 'en' else (
            msgid if en == msgid else format_html('{}<i lang="en" dir="ltr">{}</i>', msgid, en))
    return out


@workshop_required(roles=STAFF)
def invoice_list(request):
    invoices = Invoice.objects.filter(workshop=request.workshop).select_related('order__vehicle', 'order__customer')
    return render(request, 'billing/list.html', {'invoices': invoices[:200]})


@workshop_required(roles=STAFF)
@require_POST
def invoice_create(request, order_pk):
    o = get_object_or_404(WorkOrder, pk=order_pk, workshop=request.workshop)
    if hasattr(o, 'invoice'):
        return redirect('invoices:detail', pk=o.invoice.pk)
    if not o.items.filter(approval='approved').exists():
        messages.error(request, _('أضف بنوداً للأمر قبل إصدار الفاتورة.'))
        return redirect('orders:detail', pk=o.pk)
    inv = Invoice.objects.create(workshop=request.workshop, order=o)
    audit(request, 'invoice_create', f'#{inv.number}', f'order #{o.number}')
    return redirect('invoices:detail', pk=inv.pk)


@workshop_required(roles=STAFF)
def invoice_detail(request, pk):
    inv = get_object_or_404(Invoice.objects.select_related('order__customer', 'order__vehicle'),
                            pk=pk, workshop=request.workshop)
    verify_url = request.build_absolute_uri(f'/i/{inv.token}/')
    buf = io.BytesIO()
    qrcode.make(verify_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
    return render(request, 'billing/detail.html', {
        'invoice': inv, 'qr_svg': buf.getvalue().decode(), 'verify_url': verify_url, 'items': inv.order.items.filter(approval='approved'),
        'payments': inv.payments.select_related('cashbox'), 'form': PaymentForm(initial={'amount': inv.balance.quantize(Decimal('0.01'))}, workshop=request.workshop),
        'print': request.GET.get('print') == '1'})


@workshop_required(roles=STAFF)
def invoice_print(request, pk):
    """A4 print / save-as-PDF copy in Arabic, English or both, independent of the staff member's UI language."""
    inv = get_object_or_404(Invoice.objects.select_related('order__customer', 'order__vehicle', 'workshop'),
                            pk=pk, workshop=request.workshop)
    mode = request.GET.get('lang', 'both')
    mode = mode if mode in ('ar', 'en', 'both') else 'both'
    verify_url = request.build_absolute_uri(f'/i/{inv.token}/')
    buf = io.BytesIO()
    qrcode.make(verify_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
    methods = dict(inv.payments.model.METHODS)
    payments = []
    for p in inv.payments.all():
        lazy = methods.get(p.method, p.method)
        with translation.override('ar'):
            ar = str(lazy)
        with translation.override('en'):
            en = str(lazy)
        payments.append({'p': p, 'method': ar if mode == 'ar' else en if mode == 'en' else f'{ar} · {en}'})
    status = 'paid' if inv.balance <= 0 else 'partial' if inv.paid > 0 else 'unpaid'
    L = _labels(mode)
    return render(request, 'billing/print.html', {
        'invoice': inv, 'ws': inv.workshop, 'items': inv.order.items.filter(approval='approved'), 'payments': payments,
        'qr_svg': buf.getvalue().decode(), 'L': L, 'mode': mode, 'rtl': mode != 'en', 'status': status,
        'status_label': L['st_' + status], 'title': INVOICE_LABELS['invoice'] if mode == 'ar' else _en(INVOICE_LABELS['invoice'])})


@workshop_required(roles=STAFF)
@require_POST
def payment_add(request, pk):
    inv = get_object_or_404(Invoice, pk=pk, workshop=request.workshop)
    form = PaymentForm(request.POST, workshop=request.workshop)
    if form.is_valid():
        amount = form.cleaned_data['amount']
        if amount <= 0 or amount > inv.balance:
            messages.error(request, _('المبلغ يجب أن يكون أكبر من صفر ولا يتجاوز المتبقي.'))
        else:
            p = form.save(commit=False)
            p.invoice = inv
            p.save()
            audit(request, 'payment_add', f'#{inv.number}', f'{p.amount} ({p.method})')
    return redirect('invoices:detail', pk=inv.pk)


@workshop_required(roles=OWNER)
@require_POST
def payment_cancel(request, pk, payment_pk):
    """Undo a wrongly recorded payment. The ledger keeps the original and posts a reversal dated today."""
    inv = get_object_or_404(Invoice, pk=pk, workshop=request.workshop)
    p = get_object_or_404(Payment, pk=payment_pk, invoice=inv)
    audit(request, 'payment_cancel', f'#{inv.number}', f'{p.amount} ({p.method})')
    p.delete()
    messages.success(request, _('أُلغيت الدفعة وسُجّل قيد عكسي في الحسابات.'))
    return redirect('invoices:detail', pk=inv.pk)


def verify(request, token):
    """Public invoice verification page opened from the QR code."""
    inv = get_object_or_404(Invoice.objects.select_related('workshop', 'order__vehicle'), token=token)
    return render(request, 'billing/verify.html', {'invoice': inv})
