from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import io

import qrcode
import qrcode.image.svg

from apps.core.audit import log as audit
from apps.core.decorators import STAFF, workshop_required
from apps.workorders.models import WorkOrder
from .forms import PaymentForm
from .models import Invoice
from django.utils import translation
from django.utils.translation import gettext as _, gettext_noop as N_

# printed-invoice captions; msgids are Arabic, ``N_`` only marks them for makemessages
INVOICE_LABELS = {
    'invoice': N_('فاتورة'), 'date': N_('التاريخ'), 'customer': N_('العميل'), 'vehicle': N_('السيارة'), 'plate': N_('اللوحة'),
    'item': N_('البند'), 'qty': N_('الكمية'), 'price': N_('السعر'), 'amount': N_('الإجمالي'), 'subtotal': N_('الإجمالي الفرعي'),
    'discount': N_('الخصم'), 'total': N_('الإجمالي'), 'paid': N_('المدفوع'), 'balance': N_('المتبقي'), 'tax': N_('الرقم الضريبي:'),
    'scan': N_('امسح الرمز للتحقق من صحة الفاتورة'), 'pay': N_('طريقة الدفع'), 'payments': N_('الدفعات'), 'order': N_('أمر شغل'),
}


def _labels(mode):
    """Caption per key in 'ar', 'en', or both ("عربي / English")."""
    out = {}
    for k, msgid in INVOICE_LABELS.items():
        with translation.override('en'):
            en = translation.gettext(msgid)
        out[k] = msgid if mode == 'ar' else en if mode == 'en' else (msgid if en == msgid else f'{msgid} / {en}')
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
        'payments': inv.payments.all(), 'form': PaymentForm(initial={'amount': inv.balance.quantize(Decimal('0.01'))}),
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
    return render(request, 'billing/print.html', {
        'invoice': inv, 'ws': inv.workshop, 'items': inv.order.items.filter(approval='approved'), 'payments': inv.payments.all(),
        'qr_svg': buf.getvalue().decode(), 'L': _labels(mode), 'mode': mode, 'rtl': mode != 'en'})


@workshop_required(roles=STAFF)
@require_POST
def payment_add(request, pk):
    inv = get_object_or_404(Invoice, pk=pk, workshop=request.workshop)
    form = PaymentForm(request.POST)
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


def verify(request, token):
    """Public invoice verification page opened from the QR code."""
    inv = get_object_or_404(Invoice.objects.select_related('workshop', 'order__vehicle'), token=token)
    return render(request, 'billing/verify.html', {'invoice': inv})
