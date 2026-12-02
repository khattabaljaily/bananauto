"""Mirror documents into the append-only ledger.

Each document type has a ``*_specs`` function returning the entries it *should* have right now (an empty list when it
has no money effect any more: deleted, cancelled, zero). ``sync`` compares that with the entries currently live for
the document and, if anything that matters for money differs, posts reversals of the live ones dated today and then
the new ones. Calling it twice changes nothing, so it is safe from signals, views and the ``ledger_sync`` command.
"""
from contextvars import ContextVar
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext

from apps.core.errors import BusinessError, enforcing

from .models import Cashbox, Entry
from apps.core.templatetags.money import money

current_user = ContextVar('finance_current_user', default=None)
suppressed = ContextVar('finance_suppressed', default=False)


class defer_sync:
    """Inside this block item / order signals do not touch the ledger; the caller syncs the invoice once at the end,
    so an edit of five lines leaves one reversal and one corrected entry instead of five of each."""
    def __enter__(self):
        self._t = suppressed.set(True)

    def __exit__(self, *exc):
        suppressed.reset(self._t)

# what makes two entries "the same" money-wise; a change in any of these means reverse + re-post
MONEY = ('kind', 'date', 'cashbox_id', 'cash', 'customer_id', 'vehicle_id', 'customer_amount', 'supplier_id',
         'supplier_amount', 'employee_id', 'employee_amount', 'ref', 'extra')
CENT = Decimal('0.01')
DEFAULT = 'default'   # cashbox_id placeholder: "the box this already sits in, else the workshop's default of that kind"


def _day(dt):
    return timezone.localtime(dt).date() if dt else timezone.localdate()


def default_cashbox(ws_id, kind='cash'):
    box = Cashbox.objects.filter(workshop_id=ws_id, kind=kind, is_active=True).first()
    return box or Cashbox.objects.create(workshop_id=ws_id, kind=kind)


def prior_expense_corrections(workshop, start, end):
    """Entries booked in [start, end) that undo an expense of an EARLIER month (a deleted expense). The correction is
    dated today so a month that was read never changes, but it is not a negative expense of this month: the accounts
    screen and the report show it on its own line (owner decision 2026-12-02)."""
    return Entry.objects.filter(workshop=workshop, kind='expense', date__gte=start, date__lt=end,
                                reverses__isnull=False, reverses__date__lt=start)


def ensure_cashboxes(ws_id):
    for kind in ('cash', 'bank'):
        if not Cashbox.objects.filter(workshop_id=ws_id, kind=kind).exists():
            Cashbox.objects.create(workshop_id=ws_id, kind=kind)


def _norm(spec):
    d = {'cash': 0, 'customer_amount': 0, 'supplier_amount': 0, 'employee_amount': 0, 'cashbox_id': None, 'customer_id': None,
         'vehicle_id': None, 'supplier_id': None, 'employee_id': None, 'ref': '', 'extra': '', 'note': ''}
    d.update(spec)
    for f in ('cash', 'customer_amount', 'supplier_amount', 'employee_amount'):
        d[f] = Decimal(d[f]).quantize(CENT)
    d['ref'] = str(d['ref'])[:60]
    d['note'] = (d['note'] or '')[:200]
    return d


def _sig(d):
    return tuple(str(d[f]) for f in MONEY)


def _live(source):
    return list(Entry.objects.filter(source=source, reverses__isnull=True, reversals__isnull=True).order_by('id'))


def _reverse(e, source, today, user):
    """An entry that exactly cancels ``e`` (dated today); ``e`` itself is never touched."""
    return Entry.objects.create(
        workshop_id=e.workshop_id, date=today, kind=e.kind, source=source, reverses=e,
        cashbox_id=e.cashbox_id, cash=-e.cash, customer_id=e.customer_id, vehicle_id=e.vehicle_id,
        customer_amount=-e.customer_amount, supplier_id=e.supplier_id, supplier_amount=-e.supplier_amount,
        employee_id=e.employee_id, employee_amount=-e.employee_amount, invoice_id=e.invoice_id, po_id=e.po_id, voucher_id=e.voucher_id, ref=e.ref, extra=e.extra, note=e.note,
        created_by=user)


def check_cash(box_ids_changes):
    """Refuse a person's action that takes money out of a box that does not hold it. ``{box_id: net change}``."""
    if not enforcing.get():
        return
    for box_id, change in box_ids_changes.items():
        if change >= 0:
            continue
        balance = Entry.objects.filter(cashbox_id=box_id).aggregate(s=Sum('cash'))['s'] or Decimal('0')
        if balance < 0:
            box = Cashbox.objects.get(pk=box_id)
            raise BusinessError(gettext('رصيد «%(box)s» لا يكفي: المتاح %(have)s والمطلوب %(need)s. سجّل الإيداع أو التحصيل أولاً.')
                                % {'box': box, 'have': money((balance - change).quantize(CENT)), 'need': money((-change).quantize(CENT))})


def _check_balances(reversed_entries, new_specs):
    cash, owed = {}, {}
    for e in reversed_entries:
        if e.cashbox_id:
            cash[e.cashbox_id] = cash.get(e.cashbox_id, 0) - e.cash
    for s in new_specs:
        if s['cashbox_id']:
            cash[s['cashbox_id']] = cash.get(s['cashbox_id'], 0) + s['cash']
        if s['supplier_id']:
            owed[s['supplier_id']] = owed.get(s['supplier_id'], 0) + s['supplier_amount']
    check_cash(cash)
    # paying a supplier more than is owed (goods returned for credit may leave him owing us: that is not a payment)
    if enforcing.get() and any(s['kind'] == 'supplier_payment' for s in new_specs):
        for sup_id, change in owed.items():
            balance = Entry.objects.filter(supplier_id=sup_id).aggregate(s=Sum('supplier_amount'))['s'] or Decimal('0')
            if change < 0 and balance < 0:
                raise BusinessError(gettext('المبلغ أكبر من المستحق للمورّد (المستحق %(owed)s).') % {'owed': max(balance - change, Decimal('0')).quantize(CENT)})


def sync(ws_id, source, specs):
    live = _live(source)
    specs = [_norm(s) for s in specs]
    for s in specs:
        if s['cashbox_id'] == DEFAULT or isinstance(s['cashbox_id'], tuple):
            kind = s['cashbox_id'][1] if isinstance(s['cashbox_id'], tuple) else 'cash'
            same = next((e for e in live if e.kind == s['kind'] and e.cashbox_id and e.cashbox.kind == kind), None)
            s['cashbox_id'] = same.cashbox_id if same else default_cashbox(ws_id, kind).pk
    have = sorted(_sig({f: getattr(e, f) for f in MONEY}) for e in live)
    if have == sorted(_sig(s) for s in specs):
        for e, s in zip(live, specs):   # only the wording changed: notes are not money, keep them current
            if e.note != s['note'] and len(live) == 1:
                Entry.objects.filter(pk=e.pk).update(note=s['note'])
        return False
    user = current_user.get()
    today = timezone.localdate()
    with transaction.atomic():
        for e in live:
            _reverse(e, source, today, user)
        for s in specs:
            Entry.objects.create(workshop_id=ws_id, source=source, created_by=user, **s)
        _check_balances(live, specs)
    return True


def reverse_all(source):
    """The document is gone: reverse whatever it still has in the ledger."""
    live = _live(source)
    if live:
        sync(live[0].workshop_id, source, [])


# ── what each document should have in the ledger ─────────────────────────────

def invoice_specs(inv):
    o = inv.order
    if o.status == 'cancelled' or not inv.total:
        return []
    return [dict(kind='invoice', date=_day(inv.issued_at), customer_id=o.customer_id, vehicle_id=o.vehicle_id,
                 customer_amount=inv.total, invoice_id=inv.pk, ref=inv.number)]


def payment_specs(p):
    inv = p.invoice
    o = inv.order
    box = p.cashbox_id or ('default', 'cash' if p.method == 'cash' else 'bank')
    return [dict(kind='refund' if p.amount < 0 else 'payment', date=_day(p.paid_at), cashbox_id=box, cash=p.amount, customer_id=o.customer_id,
                 vehicle_id=o.vehicle_id, customer_amount=-p.amount, invoice_id=inv.pk, ref=inv.number, extra=p.method)]


def expense_specs(e):
    return [dict(kind='expense', date=e.date, cashbox_id=e.cashbox_id or DEFAULT, cash=-e.amount, extra=e.category,
                 note=e.note)]


def package_specs(pp):
    if not pp.price_paid:
        return []
    return [dict(kind='package', date=_day(pp.purchased_at), cashbox_id=DEFAULT, cash=pp.price_paid,
                 customer_id=pp.customer_id, ref=pp.package.name)]


def po_specs(po):
    """Orders received before receipts became stock movements are owed as a whole; newer ones post per receipt."""
    if po.status != 'received' or not po.total or po.moves.exists():
        return []
    return [dict(kind='purchase', date=_day(po.received_at or po.created_at), supplier_id=po.supplier_id,
                 supplier_amount=po.total, po_id=po.pk, ref=po.number, note=po.note)]


def movement_specs(m):
    """Money effect of a stock movement: goods received / bought on account, paid at once, or returned to a supplier."""
    if m.unit_cost is None or m.reason not in ('receive', 'purchase', 'return_out'):
        return []
    total = abs(m.delta) * m.unit_cost
    if not total:
        return []
    day, sup, name = _day(m.created_at), m.supplier_id, m.part.name
    if m.reason == 'receive':
        if not (m.po_id and sup):
            return []
        return [dict(kind='purchase', date=day, supplier_id=sup, supplier_amount=total, po_id=m.po_id, ref=m.po.number, note=name)]
    if m.reason == 'purchase':
        out = []
        if sup:
            out.append(dict(kind='purchase', date=day, supplier_id=sup, supplier_amount=total, ref=name))
        if m.cashbox_id:
            out.append(dict(kind='supplier_payment' if sup else 'purchase', date=day, cashbox_id=m.cashbox_id, cash=-total,
                            supplier_id=sup, supplier_amount=-total if sup else 0, ref=name))
        return out
    out = [dict(kind='purchase_return', date=day, supplier_id=sup, supplier_amount=-total, ref=name)]
    if m.cashbox_id:   # the supplier handed the money back instead of crediting us
        out.append(dict(kind='supplier_refund', date=day, cashbox_id=m.cashbox_id, cash=total, supplier_id=sup,
                        supplier_amount=total, ref=name))
    return out


def post_movement(m):
    """Stock movements are immutable, so each posts once; a reversing movement cancels its original's entries."""
    source = f'stock:{m.pk}'
    if Entry.objects.filter(source=source).exists():
        return
    if m.reverses_id:
        today, user = timezone.localdate(), current_user.get()
        with transaction.atomic():
            undone = list(Entry.objects.filter(source=f'stock:{m.reverses_id}', reverses__isnull=True))
            for e in undone:
                _reverse(e, source, today, user)
            _check_balances(undone, [])
        return
    specs = movement_specs(m)
    if specs:
        sync(m.part.workshop_id, source, specs)


# ── staff ────────────────────────────────────────────────────────────────────

def advance_specs(a):
    """An advance leaves a cash box and makes the employee owe the workshop; recovering it needs no entry of its own:
    the pay slip just pays him less."""
    if a.status == 'cancelled':
        return []
    return [dict(kind='advance', date=a.date, cashbox_id=a.cashbox_id, cash=-a.amount, employee_id=a.employee_id,
                 employee_amount=-a.amount, note=a.note)]


def incentive_specs(i):
    """A bonus / deduction counts the day it is given; a bonus paid at once also leaves a cash box."""
    if i.status == 'cancelled':
        return []
    base = dict(date=i.date, employee_id=i.employee_id, note=i.description)
    if i.kind == 'deduction':
        return [dict(base, kind='deduction', employee_amount=-i.amount)]
    out = [dict(base, kind='bonus', employee_amount=i.amount)]
    if i.payout == 'immediate' and i.cashbox_id:
        out.append(dict(base, kind='staff_payment', extra='bonus', cashbox_id=i.cashbox_id, cash=-i.amount,
                        employee_amount=-i.amount))
    return out


def payslip_specs(p):
    """A paid pay slip books the basic pay at the end of its period (or the payment day, if earlier) and pays the net. Bonuses, deductions and
    advances are already on the employee's account from the day they were made, so the net is what is left."""
    if p.status != 'paid':
        return []
    period = f'{p.period_start:%Y-%m-%d} → {p.period_end:%Y-%m-%d}'
    out = []
    paid = p.paid_at or p.period_end
    if p.base_amount:   # booked at the period's end, or the day it was paid when that comes first (a mid-month payment)
        out.append(dict(kind='salary', date=min(p.period_end, paid), employee_id=p.employee_id, employee_amount=p.base_amount, ref=period))
    if p.net > 0:
        out.append(dict(kind='staff_payment', extra='salary', date=paid, cashbox_id=p.cashbox_id,
                        cash=-p.net, employee_id=p.employee_id, employee_amount=-p.net, ref=period))
    return out


def cashbox_specs(box):
    if not box.opening_balance:
        return []
    return [dict(kind='opening', date=_day(box.created_at), cashbox_id=box.pk, cash=box.opening_balance)]


def voucher_specs(v):
    if v.cancelled_at:
        return []
    base = dict(kind=v.kind, date=v.date, voucher_id=v.pk, note=v.note)
    a = v.amount
    if v.kind == 'transfer':
        return [dict(base, cashbox_id=v.cashbox_id, cash=-a), dict(base, cashbox_id=v.to_cashbox_id, cash=a)]
    if v.kind == 'supplier_payment':
        return [dict(base, cashbox_id=v.cashbox_id, cash=-a, supplier_id=v.supplier_id, supplier_amount=-a)]
    return [dict(base, cashbox_id=v.cashbox_id, cash=-a if v.kind == 'owner_out' else a)]


def sync_obj(obj):
    """Dispatch by document type."""
    from apps.billing.models import Invoice, Payment
    from apps.core.models import Expense
    from apps.customers.models import PackagePurchase
    from apps.inventory.models import PurchaseOrder
    from apps.payroll.models import Advance, Incentive, Payslip
    from .models import Voucher
    table = {Invoice: ('invoice', invoice_specs), Payment: ('payment', payment_specs), Expense: ('expense', expense_specs),
             PackagePurchase: ('package', package_specs), PurchaseOrder: ('po', po_specs),
             Cashbox: ('cashbox', cashbox_specs), Voucher: ('voucher', voucher_specs),
             Advance: ('advance', advance_specs), Incentive: ('incentive', incentive_specs), Payslip: ('payslip', payslip_specs)}
    prefix, fn = table[type(obj)]
    ws_id = obj.invoice.workshop_id if isinstance(obj, Payment) else obj.workshop_id
    return sync(ws_id, f'{prefix}:{obj.pk}', fn(obj))


def sync_workshop(ws_id):
    """Bring a whole workshop's ledger in line with its documents (idempotent)."""
    from apps.billing.models import Invoice, Payment
    from apps.core.models import Expense
    from apps.customers.models import PackagePurchase
    from apps.inventory.models import PurchaseOrder
    from apps.payroll.models import Advance, Incentive, Payslip
    from .models import Voucher
    ensure_cashboxes(ws_id)
    n = 0
    for qs in (Cashbox.objects.filter(workshop_id=ws_id),
               Invoice.objects.filter(workshop_id=ws_id).select_related('order'),
               Payment.objects.filter(invoice__workshop_id=ws_id).select_related('invoice__order'),
               Expense.objects.filter(workshop_id=ws_id),
               PackagePurchase.objects.filter(workshop_id=ws_id).select_related('package'),
               PurchaseOrder.objects.filter(workshop_id=ws_id, status='received'),
               Voucher.objects.filter(workshop_id=ws_id),
               Advance.objects.filter(workshop_id=ws_id), Incentive.objects.filter(workshop_id=ws_id),
               Payslip.objects.filter(workshop_id=ws_id)):
        for obj in qs:
            n += sync_obj(obj)
    from apps.inventory.models import StockMovement
    for m in StockMovement.objects.filter(part__workshop_id=ws_id).exclude(reason='order').order_by('id').select_related('part', 'po'):
        if not Entry.objects.filter(source=f'stock:{m.pk}').exists():
            post_movement(m)
            n += Entry.objects.filter(source=f'stock:{m.pk}').exists()
    return n
