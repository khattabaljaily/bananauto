from django.db import models
from apps.core.models import WorkshopOwned


class Part(WorkshopOwned):
    name = models.CharField('اسم القطعة', max_length=200)
    sku = models.CharField('الكود', max_length=60, blank=True)
    quantity = models.DecimalField('الكمية بالمخزن', max_digits=10, decimal_places=2, default=0)
    min_quantity = models.DecimalField('حد التنبيه', max_digits=10, decimal_places=2, default=2)
    cost = models.DecimalField('سعر الشراء', max_digits=10, decimal_places=2, default=0)
    price = models.DecimalField('سعر البيع', max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def is_low(self):
        return self.quantity <= self.min_quantity
