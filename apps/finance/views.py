from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import DecimalField, Exists, OuterRef, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.decorators import workshop_required
from apps.core.guard import safe_next
from apps.core.numbers import number
from apps.core.models import Expense
from apps.customers.models import Customer, Vehicle
from apps.inventory.models import Supplier

from .models import Cashbox, Entry, Voucher
from .services import ensure_cashboxes, prior_expense_corrections
from apps.core.templatetags.money import money

ZERO = Value(Decimal('0'), output_field=DecimalField(max_digits=12, decimal_places=2))
CASH_IN = ('payment', 'package', 'income', 'owner_in', 'supplier_refund')
CASH_OUT = ('expense', 'supplier_payment', 'owner_out', 'purchase', 'advance', 'staff_payment', 'refund')


def _month(request):
    try:
        y, m = map(int, request.GET.get('month', '').split('-'))
        start = date(y, m, 1)
    except ValueError:
        t = timezone.localdate()
        start = date(t.year, t.month, 1)
    return start, date(start.year + (start.month == 12), start.month % 12 + 1, 1)


def _period(request):
    """Statement period from ?from=&to= (defaults: first of this month → today)."""
    today = timezone.localdate()
    try:
        start = date.fromisoformat(request.GET.get('from', ''))
    except ValueError:
        start = today.replace(day=1)
    try:
        end = date.fromisoformat(request.GET.get('to', ''))
    except ValueError:
        end = today
    return (start, end) if start <= end else (end, start)


def _entries(ws):
    return (Entry.objects.filter(workshop=ws)
            .annotate(was_reversed=Exists(Entry.objects.filter(reverses=OuterRef('pk'))))
            .select_related('cashbox', 'voucher__cashbox', 'voucher__to_cashbox', 'customer', 'vehicle', 'supplier',
                            'employee', 'created_by'))


def _balances(qs, key, field):
    return qs.exclude(**{key: None}).values(key).annotate(b=Sum(field)).exclude(b=0)


@workshop_required
def home(request):
    ws = request.workshop
    ensure_cashboxes(ws.pk)
    start, end = _month(request)
    boxes = Cashbox.objects.filter(workshop=ws).annotate(bal=Coalesce(Sum('entries__cash'), ZERO))
    month = Entry.objects.filter(workshop=ws, date__gte=start, date__lt=end)
    corrections = prior_expense_corrections(ws, start, end)
    corrected = corrections.aggregate(s=Sum('cash'))['s'] or 0
    flow = dict(month.exclude(cash=0).values_list('kind').annotate(s=Sum('cash')))
    flow['expense'] = flow.get('expense', 0) - corrected          # this month's own expenses only
    labels = dict(Entry.KINDS)
    cash_in = [(labels[k], flow.get(k, 0)) for k in CASH_IN]
    if corrected:
        cash_in.append((_('تصحيح مصروف شهر سابق'), corrected))      # money that came back: a deleted expense of an earlier month
    cash_out = [(labels[k], -flow.get(k, 0)) for k in CASH_OUT]
    total_in, total_out = sum(v for _l, v in cash_in), sum(v for _l, v in cash_out)
    cats = dict(Expense.CATEGORIES)
    by_cat = [(cats.get(r['extra'], r['extra']), -r['s']) for r in
              month.filter(kind='expense').exclude(pk__in=corrections.values('pk')).values('extra').annotate(s=Sum('cash')).exclude(s=0).order_by('s')]
    all_e = Entry.objects.filter(workshop=ws)
    owed = sorted(_balances(all_e, 'customer', 'customer_amount'), key=lambda r: -r['b'])
    names = dict(Customer.objects.filter(pk__in=[r['customer'] for r in owed]).values_list('pk', 'name'))
    receivables = [(r['customer'], names.get(r['customer'], '—'), r['b']) for r in owed if r['b'] > 0]
    due = sorted(_balances(all_e, 'supplier', 'supplier_amount'), key=lambda r: -r['b'])
    snames = dict(Supplier.objects.filter(pk__in=[r['supplier'] for r in due]).values_list('pk', 'name'))
    payables = [(r['supplier'], snames.get(r['supplier'], '—'), r['b']) for r in due if r['b'] > 0]
    return render(request, 'finance/home.html', {
        'boxes': boxes, 'cash_total': sum(b.bal for b in boxes), 'month': start,
        'cash_in': cash_in, 'cash_out': cash_out, 'total_in': total_in, 'total_out': total_out, 'net': total_in - total_out,
        'sales': month.filter(kind='invoice').aggregate(s=Sum('customer_amount'))['s'] or 0,
        'purchases': month.filter(kind='purchase').aggregate(s=Sum('supplier_amount'))['s'] or 0,
        'by_cat': by_cat, 'receivables': receivables[:12], 'receivable_total': sum(r[2] for r in receivables),
        'payables': payables[:12], 'payable_total': sum(r[2] for r in payables),
        'recent': _entries(ws).exclude(cash=0).order_by('-created_at', '-id')[:12],
        'voucher_kinds': Voucher.KINDS, 'active_boxes': [b for b in boxes if b.is_active],
        'suppliers': Supplier.objects.filter(workshop=ws), 'today': timezone.localdate()})


@workshop_required
def entries(request):
    ws = request.workshop
    start, end = _period(request)
    qs = _entries(ws).filter(date__gte=start, date__lte=end).order_by('-date', '-id')
    box = request.GET.get('cashbox') or ''
    kind = request.GET.get('kind') or ''
    if box.isdigit():
        qs = qs.filter(cashbox_id=box)
    if kind in dict(Entry.KINDS):
        qs = qs.filter(kind=kind)
    tot = qs.aggregate(i=Sum('cash', filter=Q(cash__gt=0)), o=Sum('cash', filter=Q(cash__lt=0)))
    return render(request, 'finance/entries.html', {
        'items': qs[:1000], 'start': start, 'end': end, 'boxes': Cashbox.objects.filter(workshop=ws),
        'kinds': Entry.KINDS, 'box': box, 'kind': kind, 'total_in': tot['i'] or 0, 'total_out': -(tot['o'] or 0)})


def _statement(request, qs, field, ctx):
    start, end = _period(request)
    qs = qs.exclude(**{field: 0})
    opening = qs.filter(date__lt=start).aggregate(s=Sum(field))['s'] or Decimal('0')
    bal, rows, dr, cr = opening, [], Decimal('0'), Decimal('0')
    for e in qs.filter(date__gte=start, date__lte=end).order_by('date', 'id'):
        amt = getattr(e, field)
        bal += amt
        dr += max(amt, 0)
        cr += max(-amt, 0)
        rows.append({'e': e, 'dr': amt if amt > 0 else None, 'cr': -amt if amt < 0 else None, 'bal': bal})
    ctx.update({'rows': rows, 'opening': opening, 'closing': bal, 'total_dr': dr, 'total_cr': cr,
                'start': start, 'end': end, 'field': field})
    return render(request, 'finance/statement.html', ctx)


@workshop_required
def cashbox_statement(request, pk):
    box = get_object_or_404(Cashbox, pk=pk, workshop=request.workshop)
    return _statement(request, _entries(request.workshop).filter(cashbox=box), 'cash', {
        'title': _('كشف خزينة'), 'subject': str(box), 'dr_label': _('داخل'), 'cr_label': _('خارج'), 'box': box})


@workshop_required
def customer_statement(request, pk):
    ws = request.workshop
    cust = get_object_or_404(Customer, pk=pk, workshop=ws)
    qs = _entries(ws).filter(customer=cust)
    vehicle = None
    if (request.GET.get('vehicle') or '').isdigit():
        vehicle = get_object_or_404(Vehicle, pk=request.GET['vehicle'], workshop=ws, customer=cust)
        qs = qs.filter(vehicle=vehicle)
    return _statement(request, qs, 'customer_amount', {
        'title': _('كشف حساب سيارة') if vehicle else _('كشف حساب عميل'), 'subject': cust.name, 'customer': cust,
        'vehicle': vehicle, 'vehicles': cust.vehicles.all(), 'dr_label': _('مدين (فواتير)'), 'cr_label': _('دائن (مدفوعات)'),
        'balance_hint': _('موجب = على العميل')})


@workshop_required
def supplier_statement(request, pk):
    sup = get_object_or_404(Supplier, pk=pk, workshop=request.workshop)
    return _statement(request, _entries(request.workshop).filter(supplier=sup), 'supplier_amount', {
        'title': _('كشف حساب مورّد'), 'subject': sup.name, 'supplier': sup,
        'dr_label': _('مشتريات (علينا)'), 'cr_label': _('مدفوعات (دفعنا)'), 'balance_hint': _('موجب = مستحق للمورّد')})


@workshop_required
def employee_statement(request, pk):
    from apps.payroll.models import Employee
    emp = get_object_or_404(Employee, pk=pk, workshop=request.workshop)
    return _statement(request, _entries(request.workshop).filter(employee=emp), 'employee_amount', {
        'title': _('كشف حساب موظف'), 'subject': emp.name, 'employee': emp,
        'dr_label': _('له (راتب وحوافز)'), 'cr_label': _('عليه (سلف وخصومات ومدفوعات)'),
        'balance_hint': _('موجب = مستحق للموظف، سالب = عليه للورشة (سلف لم تُسترد)')})


def _amount(raw):
    return number(raw, allow_zero=False)


@workshop_required
@require_POST
def voucher_add(request):
    ws = request.workshop
    p = request.POST
    kind = p.get('kind')
    amount = _amount(p.get('amount'))
    box = Cashbox.objects.filter(pk=p.get('cashbox') or 0, workshop=ws, is_active=True).first()
    to_box = Cashbox.objects.filter(pk=p.get('to_cashbox') or 0, workshop=ws, is_active=True).first()
    sup = Supplier.objects.filter(pk=p.get('supplier') or 0, workshop=ws).first()
    try:
        when = date.fromisoformat(p.get('date', ''))
    except ValueError:
        when = None
    error = None
    if kind not in dict(Voucher.KINDS) or not amount or not box or not when:
        error = _('اختر النوع والخزينة واكتب مبلغاً وتاريخاً صحيحين.')
    elif when > timezone.localdate():
        error = _('لا يُقبل تاريخ في المستقبل.')
    elif kind == 'transfer' and (not to_box or to_box == box):
        error = _('اختر خزينة استلام مختلفة للتحويل.')
    elif kind == 'supplier_payment' and not sup:
        error = _('اختر المورّد.')
    if error:
        messages.error(request, error)
    else:
        v = Voucher.objects.create(workshop=ws, kind=kind, amount=amount, date=when, cashbox=box,
                                   to_cashbox=to_box if kind == 'transfer' else None,
                                   supplier=sup if kind == 'supplier_payment' else None,
                                   note=p.get('note', '')[:200], created_by=request.user)
        audit(request, 'voucher_add', f'#{v.number} {v.get_kind_display()}', v.amount)
        messages.success(request, _('تم تسجيل السند #%(n)s.') % {'n': v.number})
    return redirect(safe_next(request, 'finance:home'))


@workshop_required
@require_POST
def voucher_cancel(request, pk):
    v = get_object_or_404(Voucher, pk=pk, workshop=request.workshop)
    if not v.cancelled_at:
        v.cancelled_at, v.cancelled_by = timezone.now(), request.user
        v.save(update_fields=['cancelled_at', 'cancelled_by'])
        audit(request, 'voucher_cancel', f'#{v.number} {v.get_kind_display()}', v.amount)
        messages.success(request, _('أُلغي السند #%(n)s وسُجّل قيد عكسي.') % {'n': v.number})
    return redirect(safe_next(request, 'finance:entries'))


@workshop_required
def cashboxes(request):
    ws = request.workshop
    ensure_cashboxes(ws.pk)
    if request.method == 'POST':
        box = Cashbox.objects.filter(pk=request.POST.get('pk') or 0, workshop=ws).first() or Cashbox(workshop=ws)
        name = request.POST.get('name', '').strip()[:60]
        kind = request.POST.get('kind')
        opening = number(request.POST.get('opening_balance') or '0')
        active = request.POST.get('is_active', 'on') == 'on' if box.pk else True
        error = None
        if not ((box.pk or name) and kind in dict(Cashbox.KINDS) and opening is not None):
            error = _('اكتب اسم الخزينة ورصيداً افتتاحياً صحيحاً (غير سالب).')
        elif name and Cashbox.objects.filter(workshop=ws, name__iexact=name).exclude(pk=box.pk).exists():
            error = _('توجد خزينة بهذا الاسم.')
        elif box.pk:
            used = box.entries.exclude(kind='opening').exists()
            old = Cashbox.objects.get(pk=box.pk)
            if used and kind != old.kind:
                error = _('لا يتغير نوع خزينة عليها حركات.')
            elif used and opening != old.opening_balance:
                error = _('الرصيد الافتتاحي لا يُعدَّل بعد تسجيل حركات. استخدم سند إيداع أو سحب.')
            elif not active and old.is_active and old.balance:
                error = _('لا تُعطَّل خزينة فيها رصيد (%(b)s). حوّله أولاً.') % {'b': money(old.balance)}
        if error:
            messages.error(request, error)
            return redirect('finance:cashboxes')
        box.name, box.kind, box.opening_balance, box.is_active = name, kind, opening, active
        box.save()   # an edited opening balance is reversed and re-posted by the ledger, never overwritten
        audit(request, 'cashbox_save', str(box), opening)
        messages.success(request, _('تم حفظ الخزينة.'))
        return redirect('finance:cashboxes')
    return render(request, 'finance/cashboxes.html', {
        'boxes': Cashbox.objects.filter(workshop=ws).annotate(
            bal=Coalesce(Sum('entries__cash'), ZERO),
            used=Exists(Entry.objects.filter(cashbox=OuterRef('pk')).exclude(kind='opening'))),
        'kinds': Cashbox.KINDS})

