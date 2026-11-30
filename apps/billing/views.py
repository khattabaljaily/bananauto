from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import io

import qrcode
import qrcode.image.svg

from apps.core.audit import log as audit
from apps.core.decorators import OWNER, STAFF, workshop_required
from apps.core.numbers import number, whole
from apps.finance.models import Cashbox
from apps.finance import services as ledger
from apps.inventory.models import Part, apply_stock_delta, order_parts
from apps.workorders.forms import ItemForm
from apps.workorders.models import WorkOrder, WorkOrderItem
from .forms import PaymentForm
from .models import Invoice, InvoiceRevision, Payment
from apps.core.customer_lang import customer_page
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
    'st_unpaid': gettext_noop('غير مدفوعة'), 'thanks': gettext_noop('شكراً لثقتكم'), 'received_by': gettext_noop('توقيع المستلم'), 'st_cancelled': gettext_noop('ملغاة'),
    'revised': gettext_noop('نسخة معدّلة'),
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
    invoices = (Invoice.objects.filter(workshop=request.workshop).select_related('order__vehicle__plate_style', 'order__customer')
                .prefetch_related('order__items', 'payments'))
    return render(request, 'billing/list.html', {'invoices': invoices[:200]})


@workshop_required(roles=STAFF)
@require_POST
def invoice_create(request, order_pk):
    o = get_object_or_404(WorkOrder, pk=order_pk, workshop=request.workshop)
    if hasattr(o, 'invoice'):
        return redirect('invoices:detail', pk=o.invoice.pk)
    if o.status not in ('approved', 'in_progress', 'ready', 'delivered'):
        messages.error(request, _('لا تصدر الفاتورة قبل موافقة العميل. حوّل الأمر إلى «تمت الموافقة» عند موافقته.'))
        return redirect('orders:detail', pk=o.pk)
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
        'boxes': Cashbox.objects.filter(workshop=request.workshop, is_active=True),
        'revisions': inv.revisions.select_related('user'), 'payments': inv.payments.select_related('cashbox'), 'form': PaymentForm(initial={'amount': inv.balance.quantize(Decimal('0.01'))}, workshop=request.workshop),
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
    status = ('cancelled' if inv.order.status == 'cancelled' else 'paid' if inv.balance <= 0
              else 'partial' if inv.paid > 0 else 'unpaid')
    L = _labels(mode)
    return render(request, 'billing/print.html', {
        'invoice': inv, 'ws': inv.workshop, 'items': inv.order.items.filter(approval='approved'), 'payments': payments,
        'signatures': list(inv.order.signatures.all()),
        'qr_svg': buf.getvalue().decode(), 'L': L, 'mode': mode, 'rtl': mode != 'en', 'status': status,
        'status_label': L['st_' + status], 'title': INVOICE_LABELS['invoice'] if mode == 'ar' else _en(INVOICE_LABELS['invoice'])})


def _money(raw):
    return number(raw)


@workshop_required(roles=OWNER)   # owner's decision: changing a billed invoice (price, discount, lines) is theirs
def invoice_edit(request, pk):
    """Correct an invoice at any stage: change lines, add stock parts or free items, set the discount.

    Lines of a delivered order that are stock parts move stock by the difference (less = a customer return, more =
    taken from stock); the ledger gets one reversal of the old invoice entry and one corrected entry; the edit is kept
    with its reason in the invoice's history. The total may not drop below what the customer already paid."""
    inv = get_object_or_404(Invoice.objects.select_related('order__customer', 'order__vehicle'), pk=pk, workshop=request.workshop)
    o = inv.order
    ws = request.workshop
    if o.status == 'cancelled':
        messages.error(request, _('أمر الشغل ملغي، لا يمكن تعديل فاتورته.'))
        return redirect('invoices:detail', pk=inv.pk)
    items = list(o.items.filter(approval='approved').select_related('part').order_by('id'))
    for i in items:
        i.from_package = hasattr(i, 'package_use')
    new_form = ItemForm(request.POST or None, prefix='new', workshop=ws)
    if request.method == 'POST':
        p = request.POST
        reason = p.get('reason', '').strip()[:200]
        discount = _money(p.get('discount') or '0')
        rows, errors = [], []
        for i in items:
            if i.from_package:
                rows.append((i, i.quantity, i.unit_price, False))
                continue
            q, price, rm = _money(p.get(f'q_{i.pk}', i.quantity)), _money(p.get(f'p_{i.pk}', i.unit_price)), bool(p.get(f'rm_{i.pk}'))
            if q is None or price is None or (not rm and (q <= 0 or price < 0)):
                errors.append(_('كمية أو سعر غير صحيح في «%(name)s».') % {'name': i.description})
                continue
            rows.append((i, q, price, rm))
        adding = any(p.get(f'new-{f}') for f in ('description', 'part')) or p.get('new-unit_price')
        new_item = None
        if adding:
            if new_form.is_valid():
                new_item = new_form.save(commit=False)
                new_item.order = o
                if new_item.quantity <= 0 or new_item.unit_price < 0:
                    errors.append(_('كمية أو سعر غير صحيح في البند الجديد.'))
            else:
                errors.append(_('بيانات البند الجديد غير صحيحة: ') + ' '.join(sum(new_form.errors.values(), [])))
        subtotal = sum((q * price for _i, q, price, rm in rows if not rm), Decimal('0')) + (new_item.total if new_item and not errors else 0)
        if not any(not rm for _i, _q, _p, rm in rows) and not new_item:
            errors.append(_('يجب أن تبقى في الفاتورة مادة واحدة على الأقل.'))
        if discount is None or discount < 0 or discount > subtotal:
            errors.append(_('الخصم يجب أن يكون بين صفر وإجمالي البنود.'))
        elif subtotal - discount < inv.paid:
            errors.append(_('الإجمالي الجديد (%(t)s) أقل من المدفوع (%(p)s). ألغِ أو عدّل الدفعات أولاً.') % {
                't': subtotal - discount, 'p': inv.paid})
        if len(reason) < 3:
            errors.append(_('اكتب سبب التعديل.'))
        if not errors:
            changes = []
            for i, q, price, rm in rows:
                if rm:
                    changes.append({'op': 'remove', 'desc': i.description, 'old': str(i.quantity)})
                    continue
                if q != i.quantity:
                    changes.append({'op': 'qty', 'desc': i.description, 'old': str(i.quantity), 'new': str(q)})
                if price != i.unit_price:
                    changes.append({'op': 'price', 'desc': i.description, 'old': str(i.unit_price), 'new': str(price)})
            if new_item:
                changes.append({'op': 'add', 'desc': new_item.description, 'new': str(new_item.quantity)})
            if discount != inv.discount:
                changes.append({'op': 'discount', 'desc': '', 'old': str(inv.discount), 'new': str(discount)})
            if not changes:
                messages.info(request, _('لا توجد تغييرات لحفظها.'))
                return redirect('invoices:detail', pk=inv.pk)
            before_total = inv.total
            with transaction.atomic(), ledger.defer_sync():
                before = order_parts(o)
                for i, q, price, rm in rows:
                    if rm:
                        i.delete()
                    elif (q, price) != (i.quantity, i.unit_price):
                        i.quantity, i.unit_price = q, price
                        i.save(update_fields=['quantity', 'unit_price'])
                if new_item:
                    new_item.save()
                o = WorkOrder.objects.get(pk=o.pk)   # fresh items for the stock difference below
                if o.stock_deducted:
                    apply_stock_delta(o, before, order_parts(o), user=request.user, note=_('تعديل الفاتورة #%(n)s') % {'n': inv.number})
                inv.discount = discount
                inv.save()   # one ledger sync, at the final total
                InvoiceRevision.objects.create(invoice=inv, user=request.user, reason=reason, changes=changes,
                                               total_before=before_total, total_after=Invoice.objects.get(pk=inv.pk).total)
            audit(request, 'invoice_edit', f'#{inv.number}', f'{before_total} → {Invoice.objects.get(pk=inv.pk).total} · {reason}')
            for pid in order_parts(o):
                part = Part.objects.get(pk=pid)
                if part.quantity < 0:
                    messages.warning(request, _('تنبيه: رصيد «%(name)s» في المخزن أصبح %(q)s.') % {'name': part.name, 'q': part.quantity.normalize()})
            messages.success(request, _('تم حفظ تعديل الفاتورة.'))
            return redirect('invoices:detail', pk=inv.pk)
        for e in errors:
            messages.error(request, e)
    return render(request, 'billing/edit.html', {'invoice': inv, 'items': items, 'new_form': new_form,
                                                 'paid': inv.paid, 'delivered': o.stock_deducted})


@workshop_required(roles=STAFF)
@require_POST
def payment_add(request, pk):
    inv = get_object_or_404(Invoice.objects.select_related('order'), pk=pk, workshop=request.workshop)
    if inv.order.status == 'cancelled':
        messages.error(request, _('أمر الشغل ملغي: لا تُقبل دفعات على فاتورته.'))
        return redirect('invoices:detail', pk=inv.pk)
    form = PaymentForm(request.POST, workshop=request.workshop)
    if not form.is_valid():
        messages.error(request, ' '.join(e for errs in form.errors.values() for e in errs) or _('اكتب مبلغاً صحيحاً.'))
    else:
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
def refund_add(request, pk):
    """Money given back to the customer from a cash box (before cancelling a paid order, or an agreed return)."""
    inv = get_object_or_404(Invoice.objects.select_related('order'), pk=pk, workshop=request.workshop)
    amount = number(request.POST.get('amount'), allow_zero=False)
    box = Cashbox.objects.filter(pk=whole(request.POST.get('cashbox')) or 0, workshop=request.workshop, is_active=True).first()
    if amount is None or amount > inv.paid:
        messages.error(request, _('المبلغ يجب أن يكون أكبر من صفر ولا يتجاوز المدفوع (%(p)s).') % {'p': inv.paid})
    elif box is None:
        messages.error(request, _('اختر الخزينة التي يخرج منها المبلغ.'))
    else:
        Payment.objects.create(invoice=inv, amount=-amount, method='cash' if box.kind == 'cash' else 'transfer', cashbox=box)
        audit(request, 'refund_add', f'#{inv.number}', f'{amount} · {box}')
        messages.success(request, _('سُجّل رد %(a)s للعميل من «%(box)s».') % {'a': amount, 'box': box})
    return redirect('invoices:detail', pk=inv.pk)


@workshop_required(roles=OWNER)
@require_POST
def payment_cancel(request, pk, payment_pk):
    """Undo a wrongly recorded payment. The ledger keeps the original and posts a reversal dated today."""
    inv = get_object_or_404(Invoice, pk=pk, workshop=request.workshop)
    p = get_object_or_404(Payment, pk=payment_pk, invoice=inv)
    if inv.paid - p.amount < 0:
        messages.error(request, _('ألغِ «رد المبلغ» أولاً: لا يمكن أن يكون المردود أكبر من المدفوع.'))
        return redirect('invoices:detail', pk=inv.pk)
    if p.amount < 0 and inv.paid - p.amount > inv.total:
        messages.error(request, _('لا يمكن إلغاء رد المبلغ: يصير المدفوع أكبر من قيمة الفاتورة (%(t)s). عدّل الفاتورة أولاً إن كانت قيمتها خطأ.') % {'t': f'{inv.total:.2f}'})
        return redirect('invoices:detail', pk=inv.pk)
    if p.amount < 0 and inv.order.status == 'cancelled':
        messages.error(request, _('الأمر ملغي: لا يمكن إلغاء رد المبلغ.'))
        return redirect('invoices:detail', pk=inv.pk)
    audit(request, 'payment_cancel', f'#{inv.number}', f'{p.amount} ({p.method})')
    p.delete()
    messages.success(request, _('أُلغيت الدفعة وسُجّل قيد عكسي في الحسابات.'))
    return redirect('invoices:detail', pk=inv.pk)


@customer_page(lambda token: Invoice.objects.filter(token=token).values_list('order__customer__language', flat=True).first())
def verify(request, token):
    """Public invoice verification page opened from the QR code."""
    inv = get_object_or_404(Invoice.objects.select_related('workshop', 'order__vehicle'), token=token)
    return render(request, 'billing/verify.html', {'invoice': inv})
