from decimal import Decimal

from django.db import models
from django.utils import timezone

from apps.core.models import WorkshopOwned, next_number
from apps.workorders.models import new_token
from django.utils.translation import gettext_lazy as _


class Invoice(WorkshopOwned):
    number = models.PositiveIntegerField(_('رقم الفاتورة'))
    order = models.OneToOneField('workorders.WorkOrder', on_delete=models.PROTECT, related_name='invoice')
    discount = models.DecimalField(_('الخصم'), max_digits=10, decimal_places=2, default=0)
    issued_at = models.DateTimeField(default=timezone.now)
    token = models.CharField(max_length=32, db_index=True, default=new_token, editable=False)

    class Meta:
        ordering = ['-issued_at']
        unique_together = ('workshop', 'number')

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(Invoice, self.workshop)
        super().save(*args, **kwargs)

    @property
    def subtotal(self):
        return self.order.total

    @property
    def total(self):
        return self.subtotal - self.discount

    @property
    def paid(self):
        return sum((p.amount for p in self.payments.all()), Decimal('0'))

    @property
    def balance(self):
        return self.total - self.paid


class Payment(models.Model):
    METHODS = [('cash', _('نقداً')), ('card', _('بطاقة')), ('transfer', _('تحويل'))]
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(_('المبلغ'), max_digits=10, decimal_places=2)
    method = models.CharField(_('الطريقة'), max_length=10, choices=METHODS, default='cash')
    cashbox = models.ForeignKey('finance.Cashbox', null=True, blank=True, on_delete=models.PROTECT, related_name='+',
                                verbose_name=_('الخزينة'))  # empty → cash box for cash, bank for card / transfer
    paid_at = models.DateTimeField(default=timezone.now)
