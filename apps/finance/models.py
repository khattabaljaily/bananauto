"""Simple operational bookkeeping: cash boxes, vouchers and an append-only ledger.

Every money effect is an ``Entry``. Entries are never edited or deleted: when the document behind them changes
(an edited payment, a deleted expense, a cancelled order ...) ``services.sync`` posts a *reversal* of the old entry and,
if the document still has an effect, a fresh entry. Statements therefore show the original, the reversal and the
correction on their own dates, and every running balance stays true for the day it was printed.

One entry can touch up to three accounts at once:
  ``cash``             +in / -out of ``cashbox``
  ``customer_amount``  + the customer owes more (invoice) / - he paid
  ``supplier_amount``  + we owe the supplier more (goods received) / - we paid him
"""
from django.db import models
from django.utils.translation import gettext, gettext_lazy as _

from apps.core.models import WorkshopOwned, next_number


class Cashbox(WorkshopOwned):
    KINDS = [('cash', _('خزينة نقدية')), ('bank', _('حساب بنكي'))]
    name = models.CharField(_('الاسم'), max_length=60, blank=True)
    kind = models.CharField(_('النوع'), max_length=6, choices=KINDS, default='cash')
    opening_balance = models.DecimalField(_('الرصيد الافتتاحي'), max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(_('نشطة'), default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        # the two boxes every workshop starts with have no stored name, so they read in the viewer's language
        return self.name or (gettext('الخزينة الرئيسية') if self.kind == 'cash' else gettext('البنك'))

    @property
    def balance(self):
        return self.entries.aggregate(s=models.Sum('cash'))['s'] or 0


class Voucher(WorkshopOwned):
    """A manual money movement that has no other document behind it."""
    KINDS = [('income', _('إيراد آخر')), ('supplier_payment', _('دفع لمورد')), ('transfer', _('تحويل بين الخزائن')),
             ('owner_in', _('إيداع من المالك')), ('owner_out', _('سحب المالك'))]
    number = models.PositiveIntegerField()
    kind = models.CharField(_('النوع'), max_length=20, choices=KINDS)
    date = models.DateField(_('التاريخ'))
    amount = models.DecimalField(_('المبلغ'), max_digits=12, decimal_places=2)
    cashbox = models.ForeignKey(Cashbox, on_delete=models.PROTECT, related_name='+', verbose_name=_('الخزينة'))
    to_cashbox = models.ForeignKey(Cashbox, null=True, blank=True, on_delete=models.PROTECT, related_name='+',
                                   verbose_name=_('إلى خزينة'))
    supplier = models.ForeignKey('inventory.Supplier', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                 verbose_name=_('المورّد'))
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        unique_together = ('workshop', 'number')

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(Voucher, self.workshop)
        super().save(*args, **kwargs)


class Entry(WorkshopOwned):
    KINDS = [('opening', _('رصيد افتتاحي')), ('invoice', _('فاتورة')), ('payment', _('تحصيل فاتورة')),
             ('package', _('بيع باقة')), ('expense', _('مصروف')), ('purchase', _('مشتريات')),
             ('income', _('إيراد آخر')), ('supplier_payment', _('دفع لمورد')), ('transfer', _('تحويل بين الخزائن')),
             ('owner_in', _('إيداع من المالك')), ('owner_out', _('سحب المالك')),
             ('purchase_return', _('مرتجع مشتريات')), ('supplier_refund', _('استرداد من مورد')),
             ('advance', _('سلفة موظف')), ('salary', _('راتب')), ('bonus', _('حافز')), ('deduction', _('خصم')),
             ('staff_payment', _('صرف لموظف')), ('refund', _('رد مبلغ لعميل'))]
    date = models.DateField(db_index=True)
    kind = models.CharField(max_length=20, choices=KINDS)
    source = models.CharField(max_length=40, db_index=True)   # "payment:12" — the document this entry mirrors
    reverses = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reversals')

    cashbox = models.ForeignKey(Cashbox, null=True, blank=True, on_delete=models.PROTECT, related_name='entries')
    cash = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    customer = models.ForeignKey('customers.Customer', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    vehicle = models.ForeignKey('customers.Vehicle', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    customer_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    supplier = models.ForeignKey('inventory.Supplier', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    supplier_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    employee = models.ForeignKey('payroll.Employee', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    employee_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)   # + we owe him / - he owes us

    invoice = models.ForeignKey('billing.Invoice', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    po = models.ForeignKey('inventory.PurchaseOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    voucher = models.ForeignKey(Voucher, null=True, blank=True, on_delete=models.SET_NULL, related_name='entries')
    ref = models.CharField(max_length=60, blank=True)     # invoice / order number, package name
    extra = models.CharField(max_length=20, blank=True)   # payment method or expense category code
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'id']
        indexes = [models.Index(fields=['workshop', 'date'])]

    @property
    def is_reversal(self):
        return self.reverses_id is not None

    def title(self):
        """What happened, in the viewer's language (built at display time so English pages stay English)."""
        from apps.billing.models import Payment
        from apps.core.models import Expense
        k = self.kind
        ref = f'\u2066#{self.ref}\u2069'   # "#12" isolated left-to-right so it never flips to "12#" in Arabic
        if k == 'invoice':
            t = gettext('فاتورة %(n)s') % {'n': ref}
        elif k == 'refund':
            t = gettext('رد مبلغ لعميل — فاتورة %(n)s') % {'n': ref}
        elif k == 'payment':
            t = gettext('دفعة %(method)s — فاتورة %(n)s') % {'method': dict(Payment.METHODS).get(self.extra, ''), 'n': ref}
        elif k == 'expense':
            t = gettext('مصروف: %(cat)s') % {'cat': dict(Expense.CATEGORIES).get(self.extra, '')}
        elif k == 'purchase' and self.po_id:
            t = gettext('أمر شراء %(n)s') % {'n': ref}
        elif k == 'purchase':
            t = gettext('شراء مباشر: %(name)s') % {'name': self.ref}
        elif k == 'purchase_return':
            t = gettext('مرتجع مشتريات: %(name)s') % {'name': self.ref}
        elif k == 'supplier_refund':
            t = gettext('استرداد من مورد: %(name)s') % {'name': self.ref}
        elif k == 'advance':
            t = gettext('سلفة')
        elif k == 'bonus':
            t = gettext('حافز')
        elif k == 'deduction':
            t = gettext('خصم')
        elif k == 'salary':
            t = gettext('راتب عن الفترة %(p)s') % {'p': f'\u2066{self.ref}\u2069'}   # dates read left-to-right inside Arabic
        elif k == 'staff_payment':
            t = gettext('صرف راتب %(p)s') % {'p': f'\u2066{self.ref}\u2069'} if self.extra == 'salary' else gettext('صرف حافز')
        elif k == 'supplier_payment' and self.ref and not self.voucher_id:
            t = gettext('دفع لمورد: %(name)s') % {'name': self.ref}
        elif k == 'package':
            t = gettext('بيع باقة: %(name)s') % {'name': self.ref}
        elif k == 'transfer' and self.voucher_id:
            v = self.voucher
            t = (gettext('تحويل إلى %(box)s') % {'box': v.to_cashbox} if self.cashbox_id == v.cashbox_id
                 else gettext('تحويل من %(box)s') % {'box': v.cashbox})
        else:
            t = str(self.get_kind_display())
        if self.voucher_id and k != 'transfer':
            t = gettext('%(what)s · سند %(n)s') % {'what': t, 'n': f'\u2066#{self.voucher.number}\u2069'}
        return gettext('عكس: %(what)s') % {'what': t} if self.is_reversal else t
