from django.db import models
from apps.core.models import WorkshopOwned
from django.utils.translation import gettext_lazy as _


class Part(WorkshopOwned):
    name = models.CharField(_('اسم القطعة'), max_length=200)
    sku = models.CharField(_('الكود'), max_length=60, blank=True)
    quantity = models.DecimalField(_('الكمية بالمخزن'), max_digits=10, decimal_places=2, default=0)
    min_quantity = models.DecimalField(_('حد التنبيه'), max_digits=10, decimal_places=2, default=2)
    cost = models.DecimalField(_('سعر الشراء'), max_digits=10, decimal_places=2, default=0)
    price = models.DecimalField(_('سعر البيع'), max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def is_low(self):
        return self.quantity <= self.min_quantity


class StockMovement(models.Model):
    """Audit trail of every change to a part's quantity (receiving, manual correction, use on a work order)."""
    REASONS = [('receive', _('استلام')), ('adjust', _('تعديل يدوي')), ('order', _('استهلاك بأمر شغل'))]
    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name='movements')
    delta = models.DecimalField(_('التغيّر'), max_digits=10, decimal_places=2)
    balance_after = models.DecimalField(_('الرصيد بعد الحركة'), max_digits=10, decimal_places=2)
    reason = models.CharField(_('السبب'), max_length=8, choices=REASONS)
    order = models.ForeignKey('workorders.WorkOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    user = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


def move_stock(part, delta, reason, order=None, user=None):
    """Change a part's quantity and record why. The single entry point for stock changes."""
    part.quantity += delta
    part.save(update_fields=['quantity'])
    return StockMovement.objects.create(part=part, delta=delta, balance_after=part.quantity,
                                        reason=reason, order=order, user=user)
