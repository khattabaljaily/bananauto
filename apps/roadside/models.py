from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import WorkshopOwned
from apps.workorders.models import new_token

# what the customer can tick on the SOS form; ``severity`` drives the on-screen advice (see triage.py)
SYMPTOMS = [
    ('brakes', _('الفرامل ضعيفة أو لا تعمل')),
    ('overheat', _('حرارة المحرك مرتفعة / بخار')),
    ('smoke', _('دخان أو رائحة حريق')),
    ('oil_light', _('لمبة ضغط الزيت')),
    ('steering', _('الدركسون ثقيل أو لا يستجيب')),
    ('no_start', _('السيارة لا تدور / البطارية')),
    ('flat_tire', _('بنشر أو إطار تالف')),
    ('engine_light', _('لمبة المحرك مضيئة')),
    ('noise', _('صوت غير عادي')),
    ('fuel', _('انتهى الوقود')),
    ('accident', _('حادث / اصطدام')),
    ('other', _('شيء آخر')),
]


class RoadsideRequest(WorkshopOwned):
    """A customer stuck on the road asks the workshop for help (opened from the car passport, no login)."""
    STATUSES = [('new', _('جديد')), ('dispatched', _('السائق في الطريق')), ('towed', _('تم السحب')),
                ('closed', _('مغلق')), ('cancelled', _('ملغي'))]
    vehicle = models.ForeignKey('customers.Vehicle', on_delete=models.CASCADE, related_name='roadside_requests')
    token = models.CharField(max_length=32, unique=True, default=new_token, editable=False)
    lat = models.FloatField(null=True, blank=True)
    lng = models.FloatField(null=True, blank=True)
    accuracy = models.PositiveIntegerField(_('دقة الموقع (م)'), null=True, blank=True)
    location_manual = models.BooleanField(default=False)   # the customer placed or moved the pin on the map instead of using the GPS fix
    symptoms = models.JSONField(default=list, blank=True)
    note = models.CharField(_('ملاحظة'), max_length=400, blank=True)
    contact_phone = models.CharField(_('هاتف للتواصل'), max_length=30, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default='new')
    driver_name = models.CharField(_('اسم السائق'), max_length=100, blank=True)
    driver_phone = models.CharField(_('هاتف السائق'), max_length=30, blank=True)
    order = models.ForeignKey('workorders.WorkOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_open(self):
        return self.status in ('new', 'dispatched', 'towed')

    @property
    def has_location(self):
        return self.lat is not None and self.lng is not None

    @property
    def waze_url(self):
        return f'https://waze.com/ul?ll={self.lat:.6f},{self.lng:.6f}&navigate=yes' if self.has_location else ''

    @property
    def maps_url(self):
        return f'https://www.google.com/maps?q={self.lat:.6f},{self.lng:.6f}' if self.has_location else ''

    def symptom_labels(self):
        labels = dict(SYMPTOMS)
        return [labels[s] for s in self.symptoms if s in labels]


class ValetRequest(WorkshopOwned):
    """The customer asks the workshop to collect the car from them (``pickup``) or bring it back (``delivery``)."""
    KINDS = [('pickup', _('استلام السيارة من العميل')), ('delivery', _('توصيل السيارة للعميل'))]
    STATUSES = [('new', _('جديد')), ('scheduled', _('تم تحديد الموعد')), ('on_way', _('السائق في الطريق')),
                ('done', _('تم التنفيذ')), ('cancelled', _('ملغي'))]
    vehicle = models.ForeignKey('customers.Vehicle', on_delete=models.CASCADE, related_name='valet_requests')
    kind = models.CharField(max_length=8, choices=KINDS, default='pickup')
    token = models.CharField(max_length=32, unique=True, default=new_token, editable=False)
    address = models.CharField(_('العنوان'), max_length=300, blank=True)
    lat = models.FloatField(null=True, blank=True)
    lng = models.FloatField(null=True, blank=True)
    preferred_at = models.DateTimeField(_('الموعد المفضل'))
    note = models.CharField(_('ملاحظة'), max_length=300, blank=True)
    contact_phone = models.CharField(_('هاتف للتواصل'), max_length=30, blank=True)
    fee = models.DecimalField(_('رسوم الخدمة'), max_digits=8, decimal_places=2, default=0)   # copied from the workshop at request time
    status = models.CharField(max_length=10, choices=STATUSES, default='new')
    driver_name = models.CharField(_('اسم السائق'), max_length=100, blank=True)
    driver_phone = models.CharField(_('هاتف السائق'), max_length=30, blank=True)
    order = models.ForeignKey('workorders.WorkOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_open(self):
        return self.status in ('new', 'scheduled', 'on_way')

    @property
    def has_location(self):
        return self.lat is not None and self.lng is not None

    @property
    def maps_url(self):
        return f'https://www.google.com/maps?q={self.lat:.6f},{self.lng:.6f}' if self.has_location else ''
