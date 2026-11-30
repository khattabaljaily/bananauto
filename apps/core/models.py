from django.db import models
from django.utils.translation import gettext, gettext_lazy as _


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
    subscription_ends = models.DateField(_('نهاية الاشتراك'), null=True, blank=True)
    notes = models.TextField(_('ملاحظات داخلية'), blank=True)
    phone_country_code = models.CharField(_('رمز الدولة للواتساب'), max_length=5, default='974')
    service_interval_km = models.PositiveIntegerField(_('فترة الصيانة الدورية (كم)'), default=5000)
    service_interval_months = models.PositiveIntegerField(_('فترة الصيانة الدورية (أشهر)'), default=6)
    ai_monthly_limit = models.PositiveIntegerField(_('حد التشخيصات الذكية شهرياً'), default=100)
    emergency_phone = models.CharField(_('رقم الطوارئ / السحب'), max_length=30, blank=True,
                                       help_text=_('يظهر للعميل في جواز السيارة وصفحة طلب المساعدة'))
    payment_instructions = models.TextField(_('تعليمات الدفع (تحويل بنكي...)'), blank=True,
                                            help_text=_('تظهر للعميل في صفحة الفاتورة العامة والمطبوعة'))
    queue_notifications = models.BooleanField(_('تجهيز رسائل العملاء تلقائياً'), default=True,
                                              help_text=_('عند تغيّر الحالة تُجهَّز رسالة في صندوق الرسائل لتُرسل بنقرة'))
    # public workshop page (/w/<slug>/) and valet pick-up / delivery
    slug = models.SlugField(_('رابط صفحة الورشة'), max_length=40, unique=True, null=True, blank=True)
    public_enabled = models.BooleanField(_('فعّل صفحة الورشة العامة'), default=False)
    public_about = models.TextField(_('نبذة عن الورشة'), blank=True)
    public_hours = models.CharField(_('ساعات العمل'), max_length=200, blank=True)
    public_maps_url = models.URLField(_('رابط الموقع على الخرائط'), max_length=300, blank=True)
    show_reviews = models.BooleanField(_('اعرض تقييمات العملاء في الصفحة'), default=True)
    valet_enabled = models.BooleanField(_('فعّل خدمة الاستلام والتوصيل'), default=False)
    valet_fee = models.DecimalField(_('رسوم الاستلام / التوصيل'), max_digits=8, decimal_places=2, default=0,
                                    help_text=_('تظهر للعميل قبل الطلب وتُضاف كما هي على أمر الشغل. اتركها 0 للخدمة المجانية'))
    is_active = models.BooleanField(_('نشطة'), default=True)
    # a self-registered workshop waits here until the platform approves it (when the platform setting asks for that)
    approved = models.BooleanField(_('تمت الموافقة'), default=True)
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
        return self.display_name

    @property
    def display_name(self):
        """The name in the interface language (the built-in plate kinds are translated; a name the platform owner adds shows as typed)."""
        return gettext(self.name_ar)


class Expense(WorkshopOwned):
    """Running costs of the workshop (rent, salaries ...) so reports can show real net profit."""
    CATEGORIES = [('rent', _('إيجار')), ('salaries', _('رواتب')), ('utilities', _('كهرباء وماء وإنترنت')),
                  ('tools', _('معدات وأدوات')), ('marketing', _('تسويق')), ('other', _('أخرى'))]
    category = models.CharField(_('البند'), max_length=10, choices=CATEGORIES, default='other')
    amount = models.DecimalField(_('المبلغ'), max_digits=10, decimal_places=2)
    date = models.DateField(_('التاريخ'))
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    cashbox = models.ForeignKey('finance.Cashbox', null=True, blank=True, on_delete=models.PROTECT, related_name='+',
                                verbose_name=_('الخزينة'))  # empty → the workshop's cash box
    created_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-date', '-id']


class ActivityLog(WorkshopOwned):
    """Who did what: price changes, deletions, payments, stock corrections. Read-only for the owner."""
    user = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    action = models.CharField(max_length=40)
    target = models.CharField(max_length=120, blank=True)
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


class Notification(WorkshopOwned):
    """Outbox of customer messages. They are prepared automatically and sent with one click (WhatsApp click-to-chat)."""
    STATUSES = [('pending', _('بانتظار الإرسال')), ('sent', _('أُرسلت')), ('skipped', _('تم التجاهل'))]
    phone = models.CharField(max_length=30)
    text = models.TextField()
    kind = models.CharField(max_length=30)  # e.g. status:ready, extra, sos
    order = models.ForeignKey('workorders.WorkOrder', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    status = models.CharField(max_length=8, choices=STATUSES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['status', '-created_at']


class PublicService(WorkshopOwned):
    """One line of the workshop's public price list (``price_text`` is free text such as «من 80» so it never promises a final price)."""
    name = models.CharField(_('الخدمة'), max_length=120)
    price_text = models.CharField(_('السعر الإرشادي'), max_length=60, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']


class FormToken(models.Model):
    """One carried-out form submission (see apps/core/guard.py): the same one is never carried out twice."""
    key = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class Alert(WorkshopOwned):
    """An in-app alert for one staff member (the bell in the top bar). The title is built when shown, in the reader's language."""
    KINDS = [('note', _('ملاحظة على أمر شغل'))]
    user = models.ForeignKey('accounts.User', on_delete=models.CASCADE, related_name='alerts')
    kind = models.CharField(max_length=20, choices=KINDS)
    order = models.ForeignKey('workorders.WorkOrder', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    actor = models.CharField(max_length=150, blank=True)   # who caused it, as named at the time
    text = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['user', 'is_read', '-created_at'])]

    @property
    def title(self):
        if self.kind == 'note' and self.order_id:
            return gettext('ملاحظة من %(who)s على الأمر #%(n)s') % {'who': self.actor or '—', 'n': self.order.number}
        return self.get_kind_display()

    @property
    def link(self):
        from django.urls import reverse
        return reverse('orders:detail', args=[self.order_id]) + '#notes' if self.order_id else reverse('alerts')
