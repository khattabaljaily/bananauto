from django.db import models
from django.utils.translation import gettext_lazy as _


CURRENCIES = [('QAR', _('ريال قطري QAR')), ('SAR', _('ريال سعودي SAR')), ('AED', _('درهم إماراتي AED')), ('KWD', _('دينار كويتي KWD')),
              ('BHD', _('دينار بحريني BHD')), ('OMR', _('ريال عماني OMR')), ('USD', _('دولار USD'))]
TIMEZONES = [('Asia/Qatar', _('قطر')), ('Asia/Riyadh', _('السعودية')), ('Asia/Dubai', _('الإمارات')), ('Asia/Kuwait', _('الكويت')),
             ('Asia/Bahrain', _('البحرين')), ('Asia/Muscat', _('عُمان')), ('Africa/Cairo', _('مصر')), ('Africa/Khartoum', _('السودان'))]


class Workshop(models.Model):
    """الورشة — وحدة الاشتراك الأساسية (Tenant)."""
    name = models.CharField(_('اسم الورشة'), max_length=200)
    phone = models.CharField(_('الهاتف'), max_length=30, blank=True)
    address = models.CharField(_('العنوان'), max_length=300, blank=True)
    currency = models.CharField(_('العملة'), max_length=5, default='QAR', choices=CURRENCIES)
    timezone = models.CharField(_('المنطقة الزمنية'), max_length=40, default='Asia/Qatar', choices=TIMEZONES)
    logo = models.ImageField(_('شعار الورشة'), upload_to='workshops/logos', blank=True)
    tax_number = models.CharField(_('الرقم الضريبي / السجل التجاري'), max_length=40, blank=True)
    invoice_footer = models.CharField(_('ملاحظة أسفل الفاتورة'), max_length=200, blank=True)
    plan = models.CharField(_('الباقة'), max_length=10, default='trial', choices=[('trial', _('تجريبي')), ('basic', _('أساسي')), ('pro', _('متقدم'))])
    subscription_ends = models.DateField(_('نهاية الاشتراك'), null=True, blank=True)
    notes = models.TextField(_('ملاحظات داخلية'), blank=True)
    phone_country_code = models.CharField(_('رمز الدولة للواتساب'), max_length=5, default='974')
    service_interval_km = models.PositiveIntegerField(_('فترة الصيانة الدورية (كم)'), default=5000)
    service_interval_months = models.PositiveIntegerField(_('فترة الصيانة الدورية (أشهر)'), default=6)
    ai_monthly_limit = models.PositiveIntegerField(_('حد التشخيصات الذكية شهرياً'), default=100)
    is_active = models.BooleanField(_('نشطة'), default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('ورشة')
        verbose_name_plural = _('الورش')

    def __str__(self):
        return self.name


    @property
    def subscription_expired(self):
        from django.utils import timezone as tz
        return bool(self.subscription_ends and self.subscription_ends < tz.localdate())


class WorkshopOwned(models.Model):
    """Abstract base: every row belongs to exactly one workshop."""
    workshop = models.ForeignKey(Workshop, on_delete=models.CASCADE, related_name='+')

    class Meta:
        abstract = True


def next_number(model, workshop):
    """Per-workshop running number (1, 2, 3 ...)."""
    last = model.objects.filter(workshop=workshop).aggregate(m=models.Max('number'))['m']
    return (last or 0) + 1


class PlateStyle(models.Model):
    """A licence-plate look (private, taxi, export, ...). Platform-wide; the platform owner edits these in the console
    so a redesign (or a new plate category) never needs a code change."""
    LAYOUTS = [
        ('single', _('صف واحد: شريط العلم + «قطر» + الرقم')),
        ('panel', _('لوحة جانبية (أجرة / تصدير): خانتان على الجانب + الرقم')),
        ('stacked', _('الرقم فوق وخانتان تحته (شرطة)')),
        ('armed', _('رأس + أرقام عربية فوق لاتينية (الجيش)')),
        ('diplomatic', _('ثلاثة أعمدة: قطر | رقم فوق خط | هيئة سياسية CD (دبلوماسي)')),
        ('block', _('شبه مربعة: QATAR عمودي + «قطر» فوق الرقم (نقل عام / شاحنة)')),
    ]
    code = models.SlugField(_('الرمز'), max_length=30, unique=True)
    name_ar = models.CharField(_('الاسم'), max_length=60)
    layout = models.CharField(_('التخطيط'), max_length=10, choices=LAYOUTS, default='single')
    bg_color = models.CharField(_('لون الخلفية'), max_length=7, default='#ffffff')
    text_color = models.CharField(_('لون الكتابة'), max_length=7, default='#111111')
    border_color = models.CharField(_('لون الإطار'), max_length=7, default='#1b1d22')
    show_band = models.BooleanField(_('شريط العلم (يسار اللوحة)'), default=True)
    band_color = models.CharField(_('لون الشريط'), max_length=7, default='#8a1538')
    band_zigzag = models.BooleanField(_('حافة مسنّنة للشريط'), default=True)
    band_text = models.CharField(_('كتابة الشريط'), max_length=12, default='QATAR', blank=True)
    label_ar = models.CharField(_('الكلمة العربية (قطر)'), max_length=40, default='قطر', blank=True)
    label_en = models.CharField(_('الكلمة الإنجليزية'), max_length=20, blank=True)
    side_ar = models.CharField(_('الخانة الجانبية — عربي'), max_length=30, blank=True)
    side_en = models.CharField(_('الخانة الجانبية — إنجليزي'), max_length=30, blank=True)
    face_image = models.ImageField(_('صورة وجه اللوحة (اختياري)'), upload_to='plates', blank=True,
                                   help_text=_('إن رفعتها تحل محل لون الخلفية'))
    is_active = models.BooleanField(_('مفعّلة'), default=True)
    verified = models.BooleanField(_('تم التحقق من الشكل'), default=False)
    position = models.PositiveIntegerField(_('الترتيب'), default=0)

    class Meta:
        ordering = ['position', 'id']

    def __str__(self):
        return self.name_ar
