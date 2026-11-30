from decimal import ROUND_HALF_UP, Decimal

from django.db import models, transaction
from django.utils.translation import gettext as _t
from apps.core.errors import BusinessError, enforcing
from apps.core.models import WorkshopOwned
from django.utils.translation import gettext_lazy as _


class Supplier(WorkshopOwned):
    name = models.CharField(_('اسم المورّد'), max_length=150)
    phone = models.CharField(_('الهاتف / واتساب'), max_length=30, blank=True)
    notes = models.CharField(_('ملاحظات'), max_length=250, blank=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Part(WorkshopOwned):
    UNITS = [('pc', _('حبة')), ('l', _('لتر')), ('set', _('طقم')), ('box', _('كرتونة')), ('kg', _('كيلو')), ('m', _('متر'))]
    name = models.CharField(_('اسم القطعة'), max_length=200)
    sku = models.CharField(_('الكود'), max_length=60, blank=True)
    unit = models.CharField(_('الوحدة'), max_length=4, choices=UNITS, default='pc')
    quantity = models.DecimalField(_('الكمية بالمخزن'), max_digits=10, decimal_places=2, default=0)
    min_quantity = models.DecimalField(_('حد التنبيه'), max_digits=10, decimal_places=2, default=2)
    # the moving-average buying price: every purchase / receipt re-averages it (see ``move_stock``)
    cost = models.DecimalField(_('متوسط سعر الشراء'), max_digits=10, decimal_places=2, default=0)
    price = models.DecimalField(_('سعر البيع'), max_digits=10, decimal_places=2, default=0)
    supplier = models.ForeignKey('inventory.Supplier', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='parts', verbose_name=_('المورّد المعتاد'))

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def is_low(self):
        return self.quantity <= self.min_quantity

    @property
    def value(self):
        return self.quantity * self.cost


def reserved_map(workshop, exclude_order=None):
    """{part_id: quantity} promised to approved work orders that are not delivered yet (stock leaves at delivery)."""
    from django.db.models import Sum
    from apps.workorders.models import WorkOrderItem
    qs = WorkOrderItem.objects.filter(order__workshop=workshop, part__isnull=False, approval='approved',
                                      order__stock_deducted=False, order__status__in=('approved', 'in_progress', 'ready'))
    if exclude_order is not None:
        qs = qs.exclude(order=exclude_order)
    return {pid: q for pid, q in qs.values_list('part').annotate(q=Sum('quantity'))}


class StockCount(WorkshopOwned):
    """One stock-taking session; the differences it found are ordinary movements pointing back here."""
    number = models.PositiveIntegerField()
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    user = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        unique_together = ('workshop', 'number')

    def save(self, *args, **kwargs):
        if not self.number:
            from apps.core.models import next_number
            self.number = next_number(StockCount, self.workshop)
        super().save(*args, **kwargs)


class StockMovement(models.Model):
    """Append-only trail of every change to a part's quantity. A mistake is fixed by a reversing movement, never an edit."""
    REASONS = [('receive', _('استلام')), ('purchase', _('شراء مباشر')), ('order', _('استهلاك بأمر شغل')),
               ('return_in', _('مرتجع من عميل')), ('return_out', _('مرتجع لمورّد')), ('damage', _('تالف / فاقد')),
               ('count', _('تسوية جرد')), ('opening', _('رصيد افتتاحي')), ('adjust', _('تعديل يدوي'))]
    # reasons that can be undone by hand (receipts and order consumption belong to their documents)
    REVERSIBLE = ('purchase', 'return_in', 'return_out', 'damage', 'count', 'opening', 'adjust')
    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name='movements')
    delta = models.DecimalField(_('التغيّر'), max_digits=10, decimal_places=2)
    balance_after = models.DecimalField(_('الرصيد بعد الحركة'), max_digits=10, decimal_places=2)
    reason = models.CharField(_('السبب'), max_length=12, choices=REASONS)
    unit_cost = models.DecimalField(_('سعر الوحدة'), max_digits=10, decimal_places=2, null=True, blank=True)
    order = models.ForeignKey('workorders.WorkOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    supplier = models.ForeignKey('inventory.Supplier', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    po = models.ForeignKey('inventory.PurchaseOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='moves')
    cashbox = models.ForeignKey('finance.Cashbox', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    count = models.ForeignKey(StockCount, null=True, blank=True, on_delete=models.SET_NULL, related_name='moves')
    reverses = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reversals')
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    user = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    @property
    def is_reversal(self):
        return self.reverses_id is not None

    @property
    def value(self):
        return abs(self.delta) * (self.unit_cost or 0)


INBOUND = ('receive', 'purchase', 'opening')   # stock coming in at a price: these re-average the part's cost
CENT = Decimal('0.01')


def move_stock(part, delta, reason, order=None, user=None, *, unit_cost=None, supplier=None, po=None, cashbox=None,
               note='', count=None, reverses=None):
    """Change a part's quantity and record why. The single entry point for stock changes.

    Stock coming in at a price re-averages ``part.cost`` (weighted by quantity on hand; when nothing is on hand the new
    price simply replaces it). A direct purchase at zero is free goods and counts too (the owner's rule: allowed, after a
    confirmation); a purchase-order receipt at zero may be a price never typed, so it leaves the average. Everything else values the movement at the current average."""
    delta = Decimal(delta)
    # always from the stored row: the caller's copy may be older (two lines of one order hold two copies of the part)
    part.quantity, part.cost = Part.objects.select_for_update().filter(pk=part.pk).values_list('quantity', 'cost').get() if transaction.get_connection().in_atomic_block \
        else Part.objects.filter(pk=part.pk).values_list('quantity', 'cost').get()
    before = part.quantity
    if enforcing.get() and delta < 0 and before + delta < 0:
        raise BusinessError(_t('المخزون لا يكفي: «%(name)s» المتوفر %(have)s والمطلوب %(need)s. سجّل الشراء أو الاستلام أولاً.')
                            % {'name': part.name, 'have': before.normalize(), 'need': (-delta).normalize()})
    if unit_cost is not None:
        unit_cost = Decimal(unit_cost)
    free = unit_cost == 0 and reason == 'purchase' and reverses is None
    if delta > 0 and reason in INBOUND and unit_cost is not None and (unit_cost > 0 or free):
        avg = unit_cost if before <= 0 else (before * part.cost + delta * unit_cost) / (before + delta)
        part.cost = avg.quantize(CENT, ROUND_HALF_UP)
    part.quantity = before + delta
    part.save(update_fields=['quantity', 'cost'])
    return StockMovement.objects.create(
        part=part, delta=delta, balance_after=part.quantity, reason=reason, order=order, user=user,
        unit_cost=part.cost if unit_cost is None else unit_cost, supplier=supplier, po=po, cashbox=cashbox,
        note=note[:200], count=count, reverses=reverses)


def order_parts(order):
    """{part_id: quantity} of the stock parts on the order's approved lines."""
    out = {}
    for i in order.items.all():
        if i.part_id and i.approval == 'approved':
            out[i.part_id] = out.get(i.part_id, Decimal('0')) + i.quantity
    return out


def apply_stock_delta(order, before, after, user=None, note=''):
    """An edit of an order whose parts already left the shelf: more of a part is taken from stock, less goes back
    (a customer return). Only the difference moves, so it never depends on how the order was delivered."""
    for pid in set(before) | set(after):
        diff = after.get(pid, Decimal('0')) - before.get(pid, Decimal('0'))
        if not diff:
            continue
        part = Part.objects.get(pk=pid)
        move_stock(part, -diff, 'order' if diff > 0 else 'return_in', order=order, user=user, note=note)


def reverse_movement(m, user=None, note=''):
    """Undo a movement with an opposite one (same price, same party / box) that points back at it."""
    return move_stock(m.part, -m.delta, m.reason, order=m.order, user=user, unit_cost=m.unit_cost, supplier=m.supplier,
                      po=m.po, cashbox=m.cashbox, note=note, count=m.count, reverses=m)


class PurchaseOrder(WorkshopOwned):
    STATUSES = [('draft', _('مسودة')), ('sent', _('أُرسل للمورّد')), ('partial', _('استلام جزئي')), ('received', _('تم الاستلام')),
                ('cancelled', _('ملغي'))]
    number = models.PositiveIntegerField()
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL, related_name='orders')
    status = models.CharField(max_length=10, choices=STATUSES, default='draft')
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ('workshop', 'number')

    def save(self, *args, **kwargs):
        if not self.number:
            from apps.core.models import next_number
            self.number = next_number(PurchaseOrder, self.workshop)
        super().save(*args, **kwargs)

    @property
    def total(self):
        return sum((l.total for l in self.lines.all()), Decimal('0'))

    @property
    def received_total(self):
        return sum((l.received * l.unit_cost for l in self.lines.all()), Decimal('0'))

    @property
    def is_open(self):
        return self.status in ('draft', 'sent', 'partial')


class PurchaseLine(models.Model):
    po = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='lines')
    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name='+')
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    received = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    @property
    def total(self):
        return self.quantity * self.unit_cost

    @property
    def remaining(self):
        return max(self.quantity - self.received, Decimal('0'))
