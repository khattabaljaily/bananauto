from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import io

import qrcode
import qrcode.image.svg

from apps.core.decorators import STAFF, workshop_required
from apps.workorders.models import WorkOrder
from .forms import PaymentForm
from .models import Invoice
from django.utils.translation import gettext as _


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
    if not o.items.exists():
        messages.error(request, _('أضف بنوداً للأمر قبل إصدار الفاتورة.'))
        return redirect('orders:detail', pk=o.pk)
    inv = Invoice.objects.create(workshop=request.workshop, order=o)
    return redirect('invoices:detail', pk=inv.pk)


@workshop_required(roles=STAFF)
def invoice_detail(request, pk):
    inv = get_object_or_404(Invoice.objects.select_related('order__customer', 'order__vehicle'),
                            pk=pk, workshop=request.workshop)
    verify_url = request.build_absolute_uri(f'/i/{inv.token}/')
    buf = io.BytesIO()
    qrcode.make(verify_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
    return render(request, 'billing/detail.html', {
        'invoice': inv, 'qr_svg': buf.getvalue().decode(), 'verify_url': verify_url, 'items': inv.order.items.all(),
        'payments': inv.payments.all(), 'form': PaymentForm(initial={'amount': inv.balance.quantize(Decimal('0.01'))}),
        'print': request.GET.get('print') == '1'})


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
    return redirect('invoices:detail', pk=inv.pk)


def verify(request, token):
    """Public invoice verification page opened from the QR code."""
    inv = get_object_or_404(Invoice.objects.select_related('workshop', 'order__vehicle'), token=token)
    return render(request, 'billing/verify.html', {'invoice': inv})
