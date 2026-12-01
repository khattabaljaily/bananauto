from django.db import models
from apps.core.models import WorkshopOwned
from apps.workorders.models import new_token
from django.utils.translation import gettext_lazy as _

from apps.core import customer_lang


class Customer(WorkshopOwned):
    name = models.CharField(_('الاسم'), max_length=200)
    phone = models.CharField(_('الهاتف / واتساب'), max_length=30)
    qid = models.CharField(_('الرقم الشخصي (QID)'), max_length=15, blank=True, db_index=True)
    notes = models.TextField(_('ملاحظات'), blank=True)
    language = models.CharField(_('لغة العميل'), max_length=2, choices=customer_lang.CHOICES, default=customer_lang.DEFAULT,
                                help_text=_('لغة رسائل الواتساب وصفحات العميل.'))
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
    # asked from the public page for a registered plate, with a number that is not its owner's: staff check before confirming
    phone_differs = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['handled', 'preferred_date']


class ServicePackage(WorkshopOwned):
    """Prepaid bundle, e.g. '5 oil changes' sold once and redeemed visit by visit."""
    name = models.CharField(_('اسم الباقة'), max_length=120)
    description = models.CharField(_('الوصف'), max_length=250, blank=True)
    price = models.DecimalField(_('السعر'), max_digits=10, decimal_places=2)
    sessions = models.PositiveSmallIntegerField(_('عدد الزيارات'), default=5)
    valid_days = models.PositiveSmallIntegerField(_('الصلاحية (أيام)'), default=365)
    is_active = models.BooleanField(_('مفعّلة'), default=True)

    class Meta:
        ordering = ['-is_active', 'name']

    def __str__(self):
        return self.name


class PackagePurchase(WorkshopOwned):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='packages')
    package = models.ForeignKey(ServicePackage, on_delete=models.PROTECT, related_name='purchases')
    remaining = models.PositiveSmallIntegerField()
    price_paid = models.DecimalField(max_digits=10, decimal_places=2)
    purchased_at = models.DateTimeField(auto_now_add=True)
    expires_on = models.DateField()

    class Meta:
        ordering = ['-purchased_at']

    @property
    def is_valid(self):
        from django.utils import timezone
        return self.remaining > 0 and self.expires_on >= timezone.localdate()


class PackageUse(models.Model):
    purchase = models.ForeignKey(PackagePurchase, on_delete=models.CASCADE, related_name='uses')
    order = models.ForeignKey('workorders.WorkOrder', on_delete=models.CASCADE, related_name='+')
    item = models.OneToOneField('workorders.WorkOrderItem', null=True, blank=True, on_delete=models.SET_NULL, related_name='package_use')
    used_at = models.DateTimeField(auto_now_add=True)
