"""Staff business rules. Every function returns the saved document or raises ``PayrollError`` with a message fit for the
screen; the ledger postings happen through the model signals in apps.finance."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.billing.models import Invoice
from apps.core.dates import day_range
from apps.core.errors import BusinessError
from apps.core.numbers import MAX_MONEY, number

from .models import Advance, Employee, Incentive, Payslip

CENT = Decimal('0.01')


class PayrollError(BusinessError):
    pass


def _money(value, field=''):
    d = number(str(value).strip(), minimum=-MAX_MONEY)
    if d is None:
        raise PayrollError(_('مبلغ غير صحيح.'))
    return d


def _not_future(day):
    if day and day > timezone.localdate():
        raise PayrollError(_('لا يُقبل تاريخ في المستقبل.'))


def _still_here(employee):
    if employee.deleted_at:
        raise PayrollError(_('هذا الشخص محذوف: لا تتغير سجلاته.'))


def overlapping_pay(employee, start, end, exclude=None):
    """A slip that already pays basic salary for part of this period (draft or paid), or None."""
    qs = employee.payslips.exclude(status='cancelled').filter(base_amount__gt=0, period_start__lte=end, period_end__gte=start)
    return qs.exclude(pk=exclude).first()


def delete_blocker(employee):
    """Why this person cannot be deleted yet (money still open), or '' when nothing is outstanding."""
    if employee.balance or employee.pending_advances:
        return _('لا يمكن الحذف: في حسابه مبلغ لم يُسوَّ (رصيد أو سلفة). سوِّ الحساب من الرواتب أو السلف ثم احذف.')
    if employee.payslips.filter(status='draft').exists():
        return _('لا يمكن الحذف: له كشف راتب مسودة. ادفعه أو احذفه أولاً.')
    if employee.incentives.filter(status='pending').exists():
        return _('لا يمكن الحذف: له حافز أو خصم لم يدخل في راتب. ألغه أو اصرفه أولاً.')
    return ''


def delete_person(employee):
    """Delete an employee or technician together with their sign-in account (an owner's account is never touched)."""
    reason = delete_blocker(employee)
    if reason:
        raise PayrollError(reason)
    user = employee.user
    if user:   # open jobs go back to «no technician» so they are seen and given to someone else
        from apps.workorders.models import release_technician
        release_technician(user)
    if user and user.role == 'owner':
        employee.user = None
        user = None
    employee.deleted_at = timezone.now()
    employee.is_active = False
    employee.save(update_fields=['deleted_at', 'is_active', 'user'])
    if user and not user.username.startswith(user.DELETED_PREFIX):
        user.delete_account()


def create_advance(ws, user, employee, amount, date, cashbox, note=''):
    amount = _money(amount)
    if amount <= 0:
        raise PayrollError(_('المبلغ يجب أن يكون أكبر من صفر.'))
    _not_future(date)
    return Advance.objects.create(workshop=ws, employee=employee, amount=amount, date=date, cashbox=cashbox,
                                  note=note[:200], created_by=user)


def cancel_advance(adv):
    """Only an advance that was not deducted yet; the ledger gets the reversal (the cash goes back to the box)."""
    _still_here(adv.employee)
    if adv.status != 'pending' or adv.payslip_id:
        raise PayrollError(_('لا يمكن إلغاء سلفة مخصومة أو مرتبطة بكشف راتب.'))
    adv.status = 'cancelled'
    adv.save(update_fields=['status'])
    return adv


def create_incentive(ws, user, employee, kind, amount, description, date, payout='with_salary', cashbox=None):
    amount = _money(amount)
    if amount <= 0:
        raise PayrollError(_('المبلغ يجب أن يكون أكبر من صفر.'))
    if not description.strip():
        raise PayrollError(_('اكتب وصفاً للحافز أو الخصم.'))
    _not_future(date)
    if kind == 'deduction':
        payout, cashbox = 'with_salary', None
    if payout == 'immediate' and not cashbox:
        raise PayrollError(_('اختر الخزينة للصرف الفوري.'))
    return Incentive.objects.create(workshop=ws, employee=employee, kind=kind, amount=amount, description=description.strip()[:200],
                                    date=date, payout=payout, cashbox=cashbox if payout == 'immediate' else None,
                                    status='paid' if payout == 'immediate' else 'pending', created_by=user)


def cancel_incentive(inc):
    """A pending item, or a bonus that was paid at once (its cash goes back); never one a paid pay slip already used."""
    _still_here(inc.employee)
    if inc.status == 'cancelled' or (inc.status == 'paid' and inc.payout != 'immediate') or inc.payslip_id:
        raise PayrollError(_('لا يمكن إلغاء حافز أو خصم محسوب في كشف راتب.'))
    inc.status = 'cancelled'
    inc.save(update_fields=['status'])
    return inc


def technician_earnings(employee, start, end):
    """The labour (not parts) of cars the employee worked on, counted only when the customer has paid the invoice in
    full, in the period of the last payment; discounts are shared out in proportion. Returns (total, orders)."""
    if not employee.user_id:
        return Decimal('0'), []
    t0, t1 = day_range(start, end + timedelta(days=1))
    uid = employee.user_id
    invs = (Invoice.objects.filter(Q(order__assignments__user_id=uid) | Q(order__items__technician_id=uid),
                                   workshop=employee.workshop)
            .distinct().select_related('order__vehicle')
            .prefetch_related('payments', 'order__items', 'order__assignments'))
    total, orders = Decimal('0'), []
    for inv in invs:
        if inv.order.status == 'cancelled' or inv.balance > 0 or not inv.total:
            continue
        last = max((p.paid_at for p in inv.payments.all()), default=None)
        if last is None or not (t0 <= last < t1):
            continue
        labor = inv.order.labor_shares().get(uid, Decimal('0'))
        net = (labor * inv.total / inv.subtotal).quantize(CENT) if inv.subtotal else Decimal('0')
        if net > 0:
            total += net
            orders.append((inv, net))
    return total, orders


@transaction.atomic
def create_payslip(ws, user, employee, start, end, base, cashbox, advance_ids=(), incentive_ids=(), commission_pct=None,
                   units=None, note=''):
    if end < start:
        raise PayrollError(_('تاريخ نهاية الفترة قبل بدايتها.'))
    base = _money(base or '0')
    if base < 0:
        raise PayrollError(_('الأساسي لا يكون سالباً.'))
    other = base > 0 and overlapping_pay(employee, start, end)
    if other:
        raise PayrollError(_('الراتب الأساسي لهذه الفترة محسوب في الكشف #%(n)s. لصرف حوافز أو خصم سلف اجعل الأساسي صفراً.') % {'n': other.number})
    advances = list(Advance.objects.select_for_update().filter(workshop=ws, employee=employee, status='pending', payslip__isnull=True,
                                                                pk__in=list(advance_ids)))
    if len(advances) != len(set(advance_ids)):
        raise PayrollError(_('إحدى السلف المختارة لم تعد قائمة. حدّث الصفحة وحاول مجدداً.'))
    items = list(Incentive.objects.select_for_update().filter(workshop=ws, employee=employee, status='pending', payslip__isnull=True,
                                                               payout='with_salary', pk__in=list(incentive_ids)))
    if len(items) != len(set(incentive_ids)):
        raise PayrollError(_('أحد الحوافز أو الخصومات المختارة لم يعد قائماً. حدّث الصفحة وحاول مجدداً.'))
    slip = Payslip(workshop=ws, employee=employee, period_start=start, period_end=end, base_amount=base, cashbox=cashbox,
                   units=units, note=note[:200], created_by=user)
    if commission_pct:
        pct = _money(commission_pct)
        total, orders = technician_earnings(employee, start, end)
        amount = (total * pct / 100).quantize(CENT)
        if pct > 0 and amount > 0:
            items.append(Incentive.objects.create(
                workshop=ws, employee=employee, kind='bonus', amount=amount, date=end, created_by=user,
                description=_('عمولة %(p)s%% على أجور %(n)s أمر مسدّد (%(t)s)') % {'p': format(pct.normalize(), 'f'), 'n': len(orders), 't': total}))
    slip.advances_deducted = sum((a.amount for a in advances), Decimal('0'))
    slip.bonus = sum((i.amount for i in items if i.kind == 'bonus'), Decimal('0'))
    slip.deductions = sum((i.amount for i in items if i.kind == 'deduction'), Decimal('0'))
    if slip.net < 0:
        raise PayrollError(_('الصافي سالب (%(n)s): خفّض السلف أو الخصومات المختارة.') % {'n': slip.net})
    slip.save()
    Advance.objects.filter(pk__in=[a.pk for a in advances]).update(payslip=slip)
    Incentive.objects.filter(pk__in=[i.pk for i in items]).update(payslip=slip)
    return slip


@transaction.atomic
def pay_payslip(slip):
    """Pay a draft: the linked advances / bonuses / deductions are re-read first, so what is paid is exactly what is
    marked as deducted (one of them may have been cancelled since the draft was made)."""
    slip = Payslip.objects.select_for_update().get(pk=slip.pk)
    if slip.status != 'draft':
        raise PayrollError(_('الكشف ليس مسودة.'))
    _still_here(slip.employee)
    other = slip.base_amount > 0 and slip.employee.payslips.filter(status='paid', base_amount__gt=0, period_start__lte=slip.period_end,
                                                                   period_end__gte=slip.period_start).first()
    if other:
        raise PayrollError(_('الراتب الأساسي لهذه الفترة محسوب في الكشف #%(n)s. لصرف حوافز أو خصم سلف اجعل الأساسي صفراً.') % {'n': other.number})
    advances = list(slip.advance_items.filter(status='pending'))
    items = list(slip.incentive_items.filter(status='pending'))
    slip.advances_deducted = sum((a.amount for a in advances), Decimal('0'))
    slip.bonus = sum((i.amount for i in items if i.kind == 'bonus'), Decimal('0'))
    slip.deductions = sum((i.amount for i in items if i.kind == 'deduction'), Decimal('0'))
    if slip.net < 0:
        raise PayrollError(_('الصافي سالب (%(n)s): راجع السلف والخصومات.') % {'n': slip.net})
    slip.status, slip.paid_at = 'paid', timezone.localdate()
    slip.save()   # the ledger books the basic pay and the net here
    Advance.objects.filter(pk__in=[a.pk for a in advances]).update(status='deducted')
    Incentive.objects.filter(pk__in=[i.pk for i in items]).update(status='paid')
    return slip


@transaction.atomic
def cancel_payslip(slip):
    """Undo a paid slip: the money goes back in the ledger (a reversal, the original stays visible) and the advances,
    bonuses and deductions it used become pending again, free for the next slip."""
    slip = Payslip.objects.select_for_update().get(pk=slip.pk)
    if slip.status != 'paid':
        raise PayrollError(_('الكشف غير مدفوع.'))
    _still_here(slip.employee)
    slip.advance_items.filter(status='deducted').update(status='pending', payslip=None)
    slip.incentive_items.filter(status='paid').update(status='pending', payslip=None)
    slip.status = 'cancelled'
    slip.save()
    return slip


@transaction.atomic
def delete_draft(slip):
    slip = Payslip.objects.select_for_update().get(pk=slip.pk)   # the stored status, not a stale copy's
    if slip.status != 'draft':
        raise PayrollError(_('يمكن حذف المسودة فقط؛ الكشف المدفوع يُلغى.'))
    slip.advance_items.update(payslip=None)
    slip.incentive_items.update(payslip=None)
    slip.delete()
