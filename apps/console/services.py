"""Subscription rules, payments and the admin audit log."""
import calendar
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import AdminLog, PlatformSettings, SubscriptionPayment

STATES = {'pending': _('بانتظار الموافقة'), 'trial': _('تجريبي'), 'active': _('ساري'), 'grace': _('فترة سماح'), 'locked': _('منتهي'), 'suspended': _('موقوفة')}


def add_months(day, months):
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return day.replace(year=y, month=m, day=min(day.day, calendar.monthrange(y, m)[1]))


def state(ws, today=None, grace_days=None):
    """trial / active / grace / locked / suspended. A workshop with no end date never expires."""
    if not ws.approved:
        return 'pending'
    if not ws.is_active:
        return 'suspended'
    today = today or timezone.localdate()
    ends = ws.subscription_ends
    if ends is None or ends >= today:
        paid = SubscriptionPayment.objects.filter(workshop=ws, voided_at__isnull=True).exists()
        return 'active' if paid or ends is None else 'trial'
    if grace_days is None:
        grace_days = PlatformSettings.get().grace_days
    return 'grace' if today <= ends + timedelta(days=grace_days) else 'locked'


def lock_date(ws):
    """The first day the workshop is locked (end date + grace), or None."""
    if not ws.subscription_ends:
        return None
    return ws.subscription_ends + timedelta(days=PlatformSettings.get().grace_days + 1)


def log(request_or_user, action, workshop=None, detail=''):
    user = getattr(request_or_user, 'user', request_or_user)
    return AdminLog.objects.create(user=user if user and user.is_authenticated else None, action=action[:40],
                                   workshop=workshop, workshop_name=(workshop.name if workshop else '')[:200],
                                   detail=str(detail)[:300])


def _next_number(year):
    prefix = f'BA-{year}-'
    last = (SubscriptionPayment.objects.select_for_update().filter(number__startswith=prefix)
            .order_by('-number').values_list('number', flat=True).first())
    return f'{prefix}{(int(last.rsplit("-", 1)[1]) if last else 0) + 1:04d}'


@transaction.atomic
def record_payment(ws, user, amount, months, currency='QAR', method='bank', paid_on=None, reference='', note=''):
    """Save a payment and extend the subscription: the new period starts the day after the current end (or today if
    that has passed) and runs for ``months`` calendar months."""
    from apps.core.models import Workshop
    ws = Workshop.objects.select_for_update().get(pk=ws.pk)
    today = timezone.localdate()
    start = max(ws.subscription_ends + timedelta(days=1), today) if ws.subscription_ends else today
    end = add_months(start, months) - timedelta(days=1)
    paid_on = paid_on or today
    p = SubscriptionPayment.objects.create(
        workshop=ws, workshop_name=ws.name, number=_next_number(paid_on.year), amount=amount, currency=currency, method=method, months=months,
        period_start=start, period_end=end, paid_on=paid_on, reference=reference, note=note, created_by=user,
        ends_before=ws.subscription_ends, ends_before_known=True)
    ws.subscription_ends = end
    ws.save(update_fields=['subscription_ends'])
    return p


class CannotVoid(Exception):
    pass


def end_without(payment, current):
    """The end date a workshop has once ``payment`` is taken back: the one it had before it, plus any free days given
    since. The paid months never survive the cancellation."""
    before = payment.ends_before if payment.ends_before_known else payment.period_start - timedelta(days=1)
    if current and current > payment.period_end:        # free days were added on top of the paid period
        if before is None:
            return None
        return max(before, timezone.localdate()) + (current - payment.period_end)
    if current == payment.period_end or before is None or current is None:
        return before if current == payment.period_end else current
    return min(current, before)                          # the end date was shortened by hand: never lengthen it


@transaction.atomic
def void_payment(p, user, reason):
    """Cancel a payment and take its months back. Only the newest live payment of a workshop can be cancelled, so the
    end date never jumps over another payment's period. The payment stays on the list, marked cancelled."""
    from apps.core.models import Workshop
    p = SubscriptionPayment.objects.select_for_update().get(pk=p.pk)
    if p.is_void:
        raise CannotVoid(_('الدفعة ملغاة من قبل.'))
    newer = SubscriptionPayment.objects.filter(workshop_id=p.workshop_id, voided_at__isnull=True, period_start__gt=p.period_start)
    if newer.exists():
        raise CannotVoid(_('ألغِ الدفعات الأحدث لهذه الورشة أولاً.'))
    ws = Workshop.objects.select_for_update().get(pk=p.workshop_id)
    ws.subscription_ends = end_without(p, ws.subscription_ends)
    ws.save(update_fields=['subscription_ends'])
    p.voided_at, p.voided_by, p.void_reason = timezone.now(), user, reason[:200]
    p.save(update_fields=['voided_at', 'voided_by', 'void_reason'])
    return p


def _remove(model, pks, depth=0):
    """Delete rows of ``model``; when a protected relation blocks it, delete the blocking rows first, then retry."""
    from collections import defaultdict
    from django.db.models import ProtectedError
    for _try in range(30):
        try:
            model._default_manager.filter(pk__in=pks).delete()
            return
        except ProtectedError as e:
            if depth > 12:
                raise
            blockers = defaultdict(set)
            for o in e.protected_objects:
                blockers[o.__class__].add(o.pk)
            for m, ids in blockers.items():
                _remove(m, list(ids), depth + 1)
    raise RuntimeError('could not delete %s' % model.__name__)


@transaction.atomic
def purge_workshop(ws):
    """Delete a workshop and everything in it. Customers, orders, invoices, ledger entries, cash boxes and staff files
    protect each other (a ledger is never edited in normal use), so the protections are unwound here, inside one
    transaction: any failure puts everything back. The ledger's own signals are silenced, since there is nothing left to
    keep in step."""
    from apps.finance.models import Entry
    from apps.finance.services import suppressed
    from apps.inventory.models import StockMovement
    token = suppressed.set(True)
    try:
        Entry.objects.filter(workshop=ws).update(reverses=None)
        StockMovement.objects.filter(part__workshop=ws).update(reverses=None)
        _remove(type(ws), [ws.pk])
    finally:
        suppressed.reset(token)
