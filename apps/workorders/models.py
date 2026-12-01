import uuid
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.db import models

from apps.core.uploads import order_photo_path, private_storage, signature_path
from apps.core.models import WorkshopOwned, next_number
from django.utils.translation import gettext_lazy as _


def new_token():
    return uuid.uuid4().hex


class Bay(WorkshopOwned):
    """A lift / bay on the workshop floor."""
    name = models.CharField(_('اسم المنصة'), max_length=60)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']

    def __str__(self):
        return self.name


class WorkOrder(WorkshopOwned):
    STATUSES = [
        ('received', _('تم الاستلام')),
        ('quoted', _('بانتظار موافقة العميل')),
        ('approved', _('تمت الموافقة')),
        ('in_progress', _('قيد الإصلاح')),
        ('ready', _('جاهزة للتسليم')),
        ('delivered', _('تم التسليم')),
        ('cancelled', _('ملغي')),
    ]
    number = models.PositiveIntegerField(_('رقم الأمر'))
    customer = models.ForeignKey('customers.Customer', on_delete=models.PROTECT, related_name='orders')
    vehicle = models.ForeignKey('customers.Vehicle', on_delete=models.PROTECT, related_name='orders')
    odometer = models.PositiveIntegerField(_('قراءة العداد (كم)'), null=True, blank=True)
    complaint = models.TextField(_('شكوى العميل'))
    status = models.CharField(_('الحالة'), max_length=12, choices=STATUSES, default='received')
    technicians = models.ManyToManyField(settings.AUTH_USER_MODEL, through='workorders.OrderTechnician', blank=True,
                                         related_name='+', verbose_name=_('الفنيون'))
    token = models.CharField(max_length=32, unique=True, default=new_token, editable=False)
    stock_deducted = models.BooleanField(default=False, editable=False)
    zones = models.JSONField(_('مناطق العطل'), default=list, blank=True)
    bay = models.ForeignKey('workorders.Bay', null=True, blank=True, on_delete=models.SET_NULL, related_name='orders')
    started_at = models.DateTimeField(null=True, blank=True, editable=False)
    ready_at = models.DateTimeField(null=True, blank=True, editable=False)
    delivered_at = models.DateTimeField(null=True, blank=True, editable=False)
    estimated_minutes = models.PositiveIntegerField(_('الوقت المقدّر (دقيقة)'), null=True, blank=True)
    # what the customer agreed to, when, and who recorded it (the customer's own link, or a staff member's name)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    approved_by = models.CharField(max_length=150, blank=True, editable=False)
    approved_total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, editable=False)
    cancel_reason = models.CharField(max_length=200, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ('workshop', 'number')

    def __str__(self):
        return f'#{self.number}'

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(WorkOrder, self.workshop)
        super().save(*args, **kwargs)

    @property
    def total(self):
        """Only lines the customer has agreed to count; extra work waiting for approval (or declined) does not."""
        return sum((i.total for i in self.items.all() if i.approval == 'approved'), Decimal('0'))

    @property
    def billable_items(self):
        return [i for i in self.items.all() if i.approval == 'approved']

    @property
    def pending_extras(self):
        return [i for i in self.items.all() if i.approval == 'pending']

    @property
    def technician_names(self):
        return '، '.join(a.user.display_name() for a in self.assignments.all())

    def labor_shares(self):
        """{technician id: the approved labour credited to them}. A labour line goes to the technician who did it;
        the lines nobody is named on are shared equally between the order's technicians (spare cents to the first)."""
        shares, loose = {}, Decimal('0')
        for i in self.billable_items:
            if i.kind != 'labor':
                continue
            if i.technician_id:
                shares[i.technician_id] = shares.get(i.technician_id, Decimal('0')) + i.total
            else:
                loose += i.total
        team = [a.user_id for a in self.assignments.all()]
        if team and loose:
            cent = Decimal('0.01')
            loose = loose.quantize(cent)
            each = (loose / len(team)).quantize(cent, rounding=ROUND_DOWN)
            spare = int((loose - each * len(team)) / cent)
            for n, uid in enumerate(team):
                shares[uid] = shares.get(uid, Decimal('0')) + each + (cent if n < spare else 0)
        return shares

    @property
    def is_locked(self):
        """Items can't change once the customer approved, the car was delivered or an invoice exists."""
        from apps.billing.models import Invoice
        return (self.status in ('approved', 'in_progress', 'ready', 'delivered', 'cancelled')
                or bool(self.pk and Invoice.objects.filter(order_id=self.pk).exists()))


PIPELINE = ['received', 'quoted', 'approved', 'in_progress', 'ready', 'delivered']


def pipeline_steps(status):
    """The order's progress as a list of steps: done / now / todo (for steppers and the public timeline)."""
    labels = dict(WorkOrder.STATUSES)
    cur = PIPELINE.index(status) if status in PIPELINE else -1
    return [{'code': c, 'label': labels[c], 'n': i + 1,
             'state': 'done' if i < cur else 'now' if i == cur else 'todo'} for i, c in enumerate(PIPELINE)]


class WorkOrderItem(models.Model):
    KINDS = [('labor', _('أجور')), ('part', _('قطع غيار'))]
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='items')
    kind = models.CharField(_('النوع'), max_length=5, choices=KINDS, default='labor')
    description = models.CharField(_('البند'), max_length=300)
    quantity = models.DecimalField(_('الكمية'), max_digits=8, decimal_places=2, default=1)
    unit_price = models.DecimalField(_('سعر الوحدة'), max_digits=10, decimal_places=2)
    unit_cost = models.DecimalField(_('تكلفة الوحدة'), max_digits=10, decimal_places=2, default=0)
    part = models.ForeignKey('inventory.Part', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    APPROVALS = [('approved', _('معتمد')), ('pending', _('بانتظار موافقة العميل')), ('declined', _('رفضه العميل'))]
    approval = models.CharField(max_length=8, choices=APPROVALS, default='approved')
    warranty_days = models.PositiveSmallIntegerField(_('ضمان (أيام)'), default=0)
    # the check-in inspection point this line was quoted from, so the same fault is not quoted twice
    finding = models.CharField(max_length=40, blank=True, editable=False)
    photo = models.ForeignKey('workorders.OrderPhoto', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    # who did this labour line, when the order has more than one technician
    technician = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name=_('الفني المنفّذ'))

    @property
    def total(self):
        return self.quantity * self.unit_price


class OrderTechnician(models.Model):
    """One technician on a work order, with the part of the job that is theirs (electrical, mechanical …)."""
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='assignments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assignments')
    task = models.CharField(_('الجزء المسؤول عنه'), max_length=60, blank=True)
    done_at = models.DateTimeField(null=True, blank=True, editable=False)   # their own part is finished

    class Meta:
        ordering = ['id']
        unique_together = ('order', 'user')


def release_technician(user):
    """Take a person off every open order, so those jobs are seen and given to someone else. Finished orders keep them."""
    closed = ('delivered', 'cancelled')
    WorkOrderItem.objects.filter(technician=user).exclude(order__status__in=closed).update(technician=None)
    OrderTechnician.objects.filter(user=user).exclude(order__status__in=closed).delete()


class Diagnosis(models.Model):
    """AI-suggested preliminary diagnosis for a work order. Advisory only — the technician decides."""
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='diagnoses')
    result = models.JSONField(default=dict)
    model = models.CharField(max_length=60, blank=True)
    provider = models.CharField(max_length=12, default='anthropic')   # who answered: 'anthropic' or 'deepseek' (cost is priced per provider)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class OrderPhoto(models.Model):
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='photos')
    image = models.ImageField(upload_to=order_photo_path)
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    STAGES = [('other', _('عامة')), ('before', _('قبل الإصلاح')), ('after', _('بعد الإصلاح'))]
    stage = models.CharField(_('المرحلة'), max_length=6, choices=STAGES, default='other')
    public = models.BooleanField(_('أظهرها للعميل في صفحة المتابعة'), default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class AiRequest(WorkshopOwned):
    """Any AI call other than the order diagnosis (OBD lookup, customer message, photo analysis). Counts toward the quota."""
    KINDS = [('obd', _('كود OBD')), ('explain', _('شرح للعميل')), ('photo', _('تحليل صورة')), ('plate', _('قراءة لوحة'))]
    kind = models.CharField(max_length=10, choices=KINDS)
    order = models.ForeignKey(WorkOrder, null=True, blank=True, on_delete=models.CASCADE, related_name='ai_requests')
    photo = models.ForeignKey(OrderPhoto, null=True, blank=True, on_delete=models.CASCADE, related_name='analyses')
    query = models.CharField(max_length=300, blank=True)
    result = models.JSONField(default=dict)
    provider = models.CharField(max_length=12, default='anthropic')
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class ServiceRating(WorkshopOwned):
    """Customer's 1-5 star rating after delivery, left from the public tracking page."""
    order = models.OneToOneField(WorkOrder, on_delete=models.CASCADE, related_name='rating')
    stars = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class Inspection(models.Model):
    """Structured check of the car when it arrives (``in``) and when it leaves (``out``): one row per order and stage."""
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='inspections')
    stage = models.CharField(max_length=3, choices=[('in', _('فحص الاستلام')), ('out', _('فحص التسليم'))])
    results = models.JSONField(default=dict, blank=True)   # {point code: ok | warn | bad | na}
    fuel = models.CharField(_('مستوى الوقود'), max_length=3, blank=True)
    notes = models.CharField(_('ملاحظات الفحص'), max_length=500, blank=True)
    public = models.BooleanField(_('أظهره للعميل في صفحة المتابعة'), default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('order', 'stage')
        ordering = ['created_at']


class Signature(models.Model):
    """The customer's drawn signature on the device at the counter: accepts the car's recorded condition (in) or receipt (out)."""
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='signatures')
    stage = models.CharField(max_length=3, choices=[('in', _('إقرار الاستلام')), ('out', _('إقرار التسليم'))])
    image = models.ImageField(upload_to=signature_path, storage=private_storage)
    signer_name = models.CharField(_('اسم الموقّع'), max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('order', 'stage')
        ordering = ['created_at']


class InsuranceClaim(WorkshopOwned):
    """Claim file for an insurer: the order's photos, findings and quote packed in one printable / shareable page."""
    STATUSES = [('draft', _('مسودة')), ('submitted', _('أُرسلت للتأمين')), ('approved', _('وافقت شركة التأمين')),
                ('rejected', _('رُفضت')), ('paid', _('تم التحصيل'))]
    number = models.PositiveIntegerField(_('رقم الملف'))
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='claims')
    insurer = models.CharField(_('شركة التأمين'), max_length=120)
    policy_no = models.CharField(_('رقم الوثيقة'), max_length=60, blank=True)
    claim_no = models.CharField(_('رقم المطالبة لدى الشركة'), max_length=60, blank=True)
    incident_date = models.DateField(_('تاريخ الحادث'), null=True, blank=True)
    incident_note = models.TextField(_('وصف الحادث'), blank=True)
    status = models.CharField(_('الحالة'), max_length=10, choices=STATUSES, default='draft')
    approved_amount = models.DecimalField(_('المبلغ المعتمد'), max_digits=10, decimal_places=2, null=True, blank=True)
    token = models.CharField(max_length=32, unique=True, default=new_token, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ('workshop', 'number')

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(InsuranceClaim, self.workshop)
        super().save(*args, **kwargs)


class OrderNote(models.Model):
    """The follow-up log of a work order: what the technician found and did, written from the phone. Append-only."""
    order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='notes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    text = models.TextField(_('الملاحظة'), max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
