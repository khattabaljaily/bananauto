"""The life of a work order: which status may follow which, and who may move it. The one place that decides it; the
order page shows only what this allows and the server refuses everything else.

Owner's rules (2026-11-30):
- before an invoice or delivery an order may step back (its approval is then void and must be given again);
- after an invoice or delivery it never goes back: corrections go through «edit invoice»;
- cancelling an invoiced or delivered order is the owner's, with a reason, and only once nothing is paid on it;
- a technician only starts and finishes the repair of an order assigned to them.
"""
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.perms import has
from apps.core.errors import BusinessError
from apps.core.templatetags.money import money

MOVES = {
    'received': ('quoted', 'approved', 'cancelled'),
    'quoted': ('received', 'approved', 'cancelled'),
    'approved': ('received', 'quoted', 'in_progress', 'ready', 'delivered', 'cancelled'),
    'in_progress': ('received', 'quoted', 'approved', 'ready', 'delivered', 'cancelled'),
    'ready': ('received', 'quoted', 'in_progress', 'delivered', 'cancelled'),
    'delivered': ('cancelled',),
    'cancelled': ('received',),
}
BEFORE_APPROVAL = ('received', 'quoted')
APPROVED_ON = ('approved', 'in_progress', 'ready', 'delivered')
TECH_MOVES = {'approved': 'in_progress', 'in_progress': 'ready'}


def invoice_of(order):
    from apps.billing.models import Invoice
    return Invoice.objects.filter(order=order).first()


def allowed(order, user):
    """The statuses ``user`` may move ``order`` to now."""
    targets = set(MOVES.get(order.status, ()))
    if user.role == 'technician':
        mine = order.assignments.filter(user=user).exists()
        return {TECH_MOVES[order.status]} if mine and order.status in TECH_MOVES else set()
    invoiced = invoice_of(order) is not None
    delivered = order.status == 'delivered' or bool(order.delivered_at)
    if invoiced or delivered:
        targets -= set(BEFORE_APPROVAL)
        if order.status == 'cancelled':
            return set()                                    # cancelled after money or goods moved: final
    return {t for t in targets if has(user, key_for(order, t, invoiced or delivered))}


def key_for(order, new, billed):
    """The permission one move asks for."""
    if new == 'cancelled':
        return 'orders.cancel_billed' if billed else 'orders.cancel'
    if new == 'approved' and order.status in BEFORE_APPROVAL:
        return 'orders.approve'                  # recording the customer's yes on their behalf
    if new == 'delivered':
        return 'orders.deliver'
    return 'orders.status'


def check(order, new, user, reason=''):
    """Raise BusinessError when this move is not allowed."""
    if new == order.status:
        return
    if new not in allowed(order, user):
        billed = bool(invoice_of(order) or order.delivered_at)
        if user.role != 'technician' and new in MOVES.get(order.status, ()) and not has(user, key_for(order, new, billed)) \
                and not (billed and (new in BEFORE_APPROVAL or new == 'cancelled')):
            raise BusinessError(_('ليست لديك صلاحية هذا التغيير.'))
        if invoice_of(order) or order.delivered_at:
            raise BusinessError(_('الأمر مفوتر أو مسلَّم فلا يرجع لحالة سابقة. للتصحيح استخدم «تعديل الفاتورة»، وإلغاؤه للمدير.'))
        raise BusinessError(_('لا يمكن الانتقال إلى هذه الحالة من حالة الأمر الحالية. يلزم موافقة العميل قبل بدء العمل أو التسليم.'))
    if new == 'cancelled':
        inv = invoice_of(order)
        if inv and inv.paid:
            raise BusinessError(_('على فاتورة هذا الأمر مبلغ مدفوع (%(p)s). رُدّه للعميل من صفحة الفاتورة أولاً ثم ألغِ الأمر.') % {'p': money(inv.paid)})
        if (inv or order.delivered_at) and len(reason.strip()) < 3:
            raise BusinessError(_('اكتب سبب إلغاء الأمر.'))


def approval_fields(order, new, by):
    """The approval record that goes with a move: made on entering «approved», void on stepping back before it."""
    if new == 'approved' and order.status in BEFORE_APPROVAL:
        order.approved_at, order.approved_by, order.approved_total = timezone.now(), by[:150], order.total
        return ['approved_at', 'approved_by', 'approved_total']
    if new in BEFORE_APPROVAL and order.approved_at:
        order.approved_at, order.approved_by, order.approved_total = None, '', None
        return ['approved_at', 'approved_by', 'approved_total']
    return []
