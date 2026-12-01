"""Platform console: subscriptions, payments, support tickets, broadcasts, platform settings and the admin audit log.

There is one plan with every feature; the price is agreed with each workshop, so a payment is simply recorded with
whatever amount was agreed and extends the subscription by the months it covers.
"""
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.uploads import support_path
from apps.core.models import CURRENCIES


class PlatformSettings(models.Model):
    """One row (pk=1). Read it with ``PlatformSettings.get()``."""
    KINDS = [('info', _('معلومة')), ('warning', _('تنبيه'))]
    signup_open = models.BooleanField(_('التسجيل الذاتي مفتوح'), default=True,
                                      help_text=_('إذا أُغلق لا تستطيع ورشة جديدة إنشاء حساب بنفسها.'))
    signup_approval = models.BooleanField(_('الحسابات الجديدة تنتظر موافقتي'), default=True,
                                          help_text=_('إذا فُعّل لا تعمل الورشة الجديدة إلا بعد أن توافق عليها؛ وإذا أُطفئ تبدأ تجربتها فور التسجيل.'))
    trial_days = models.PositiveSmallIntegerField(_('مدة التجربة للورش الجديدة (أيام)'), default=14)
    grace_days = models.PositiveSmallIntegerField(_('أيام السماح بعد انتهاء الاشتراك'), default=7,
                                                  help_text=_('في هذه الأيام تفتح الورشة وتطبع فقط، ثم يُقفل الحساب حتى التجديد.'))
    maintenance_mode = models.BooleanField(_('وضع الصيانة'), default=False,
                                           help_text=_('يمنع دخول الورش مؤقتاً؛ طاقم المنصة يدخل عادي.'))
    maintenance_message = models.CharField(_('رسالة الصيانة'), max_length=300, blank=True)
    announcement_active = models.BooleanField(_('إظهار شريط الإعلان'), default=False)
    announcement_text = models.CharField(_('نص الإعلان'), max_length=300, blank=True)
    announcement_kind = models.CharField(_('نوع الإعلان'), max_length=8, choices=KINDS, default='info')
    contact_whatsapp = models.CharField(_('واتساب بنان (للتجديد وعروض الأسعار)'), max_length=30, blank=True,
                                        help_text=_('بالأرقام مع رمز الدولة، مثل 97450000000'))
    contact_email = models.EmailField(_('بريد بنان للتواصل'), blank=True)

    class Meta:
        verbose_name = _('إعدادات المنصة')

    @classmethod
    def get(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class SubscriptionPayment(models.Model):
    """A payment the platform records by hand. Saving it extends the workshop; cancelling it gives the months back."""
    METHODS = [('cash', _('نقداً')), ('bank', _('تحويل بنكي')), ('card', _('بطاقة')), ('other', _('أخرى'))]
    # SET_NULL, not PROTECT: deleting a workshop must not erase the platform's revenue history, so the name is kept here
    workshop = models.ForeignKey('core.Workshop', null=True, on_delete=models.SET_NULL, related_name='payments', verbose_name=_('الورشة'))
    workshop_name = models.CharField(max_length=200, blank=True)
    number = models.CharField(_('رقم الإيصال'), max_length=20, unique=True, editable=False)
    amount = models.DecimalField(_('المبلغ'), max_digits=12, decimal_places=2)
    currency = models.CharField(_('العملة'), max_length=5, choices=CURRENCIES, default='QAR')
    method = models.CharField(_('طريقة الدفع'), max_length=8, choices=METHODS, default='bank')
    months = models.PositiveSmallIntegerField(_('عدد الأشهر'), default=1)
    period_start = models.DateField(_('من'))
    period_end = models.DateField(_('إلى'))
    paid_on = models.DateField(_('تاريخ الدفع'))
    reference = models.CharField(_('مرجع الدفع (رقم التحويل...)'), max_length=60, blank=True)
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    void_reason = models.CharField(_('سبب الإلغاء'), max_length=200, blank=True)
    # the workshop's end date as it stood before this payment (empty = it had none), so cancelling can put it back;
    # ``known`` is False on payments saved before this was recorded
    ends_before = models.DateField(null=True, blank=True, editable=False)
    ends_before_known = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['-paid_on', '-id']

    def __str__(self):
        return self.number

    @property
    def is_void(self):
        return self.voided_at is not None

    @property
    def label(self):
        return self.workshop.name if self.workshop_id else self.workshop_name


class Ticket(models.Model):
    """A support conversation. ``open`` waits for the platform, ``answered`` waits for the workshop."""
    STATUSES = [('open', _('بانتظار رد بنان')), ('answered', _('تم الرد')), ('closed', _('مغلقة'))]
    workshop = models.ForeignKey('core.Workshop', on_delete=models.CASCADE, related_name='tickets')
    subject = models.CharField(_('الموضوع'), max_length=150)
    status = models.CharField(_('الحالة'), max_length=8, choices=STATUSES, default='open')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-id']


class TicketMessage(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='messages')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    from_platform = models.BooleanField(default=False)
    body = models.TextField(_('الرسالة'))
    image = models.ImageField(_('صورة (اختياري)'), upload_to=support_path, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


class Broadcast(models.Model):
    """A notice from the platform. Recipients are fixed when it is sent (a workshop that joins later does not get it)."""
    AUDIENCES = [('all', _('كل الورش النشطة')), ('expiring', _('ورش ينتهي اشتراكها خلال 7 أيام')), ('selected', _('ورش أختارها'))]
    LEVELS = [('info', _('معلومة')), ('warning', _('مهم'))]
    title = models.CharField(_('العنوان'), max_length=150)
    body = models.TextField(_('الرسالة'))
    level = models.CharField(_('الأهمية'), max_length=8, choices=LEVELS, default='info')
    audience = models.CharField(_('إلى'), max_length=10, choices=AUDIENCES, default='all')
    workshops = models.ManyToManyField('core.Workshop', related_name='broadcasts', blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


class BroadcastRead(models.Model):
    broadcast = models.ForeignKey(Broadcast, on_delete=models.CASCADE, related_name='reads')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['broadcast', 'user'], name='broadcast_read_once')]


class AdminLog(models.Model):
    """What platform staff did (payments, suspensions, logins as a workshop, settings...). Never edited."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    action = models.CharField(max_length=40)
    workshop = models.ForeignKey('core.Workshop', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    workshop_name = models.CharField(max_length=200, blank=True)   # kept when the workshop is deleted
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


class QuoteRequest(models.Model):
    """Sent from the public "request a quote" page; the platform calls back and agrees the price."""
    name = models.CharField(_('الاسم'), max_length=120)
    workshop_name = models.CharField(_('اسم الورشة'), max_length=200)
    phone = models.CharField(_('الهاتف / واتساب'), max_length=30)
    city = models.CharField(_('المدينة / الدولة'), max_length=100, blank=True)
    message = models.TextField(_('ملاحظات (عدد الفنيين، الفروع...)'), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    handled = models.BooleanField(default=False)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['handled', '-created_at']
