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
