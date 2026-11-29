from django.db import models
from apps.core.models import WorkshopOwned
from apps.workorders.models import new_token
from django.utils.translation import gettext_lazy as _


class Customer(WorkshopOwned):
    name = models.CharField(_('الاسم'), max_length=200)
    phone = models.CharField(_('الهاتف / واتساب'), max_length=30)
    notes = models.TextField(_('ملاحظات'), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Vehicle(WorkshopOwned):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='vehicles')
    plate = models.CharField(_('رقم اللوحة'), max_length=20)
    plate_style = models.ForeignKey('core.PlateStyle', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name=_('نوع اللوحة'))
    make = models.CharField(_('الماركة'), max_length=50, blank=True)
    model = models.CharField(_('الموديل'), max_length=50, blank=True)
    year = models.PositiveSmallIntegerField(_('سنة الصنع'), null=True, blank=True)
    color = models.CharField(_('اللون'), max_length=30, blank=True)
    vin = models.CharField(_('رقم الشاسيه'), max_length=30, blank=True)
    token = models.CharField(max_length=32, db_index=True, default=new_token, editable=False)
    next_service_km = models.PositiveIntegerField(_('الصيانة القادمة (كم)'), null=True, blank=True)
    next_service_date = models.DateField(_('موعد الصيانة القادمة'), null=True, blank=True)
    reminded_at = models.DateTimeField(_('آخر تذكير أُرسل'), null=True, blank=True, editable=False)

    class Meta:
        ordering = ['plate']

    def __str__(self):
        return f'{self.plate} — {self.make} {self.model}'.strip()


class BookingRequest(WorkshopOwned):
    """Appointment requested by the customer from the public car passport."""
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name='bookings')
    preferred_date = models.DateField(_('التاريخ المفضل'))
    note = models.CharField(_('ملاحظة'), max_length=300, blank=True)
    handled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['handled', 'preferred_date']
