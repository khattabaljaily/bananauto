"""Staff: employee files, advances, bonuses / deductions and pay slips.

Money effects live in the finance ledger (``Entry.employee_amount``: positive = the workshop owes the employee,
negative = the employee owes the workshop). The documents here only carry the business state; the ledger rules are in
``apps.finance.services`` and cancelling / editing anything posts reversals, so every employee statement shows the
whole story.
"""
from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import WorkshopOwned, next_number


class Employee(WorkshopOwned):
    PAY_TYPES = [('monthly', _('راتب شهري')), ('daily', _('بالأيام')), ('hourly', _('بالساعة'))]
    name = models.CharField(_('الاسم'), max_length=150)
    job_title = models.CharField(_('المسمى الوظيفي'), max_length=100, blank=True)
    phone = models.CharField(_('الهاتف'), max_length=30, blank=True)
    # a technician who signs in: lets the pay slip show the labour of the cars he worked on
    user = models.OneToOneField('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='employee_file',
                                verbose_name=_('حساب الدخول (للفنيين)'))
    pay_type = models.CharField(_('نظام الأجر'), max_length=8, choices=PAY_TYPES, default='monthly')
    rate = models.DecimalField(_('الراتب الشهري / سعر اليوم / سعر الساعة'), max_digits=12, decimal_places=2, default=0)
    hire_date = models.DateField(_('تاريخ التعيين'), null=True, blank=True)
    is_active = models.BooleanField(_('يعمل حالياً'), default=True)
    notes = models.CharField(_('ملاحظات'), max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # deleted by the owner: gone from every list and picker; the row stays so past pay slips and entries keep their name
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['-is_active', 'name']

    def __str__(self):
        return self.name

    @property
    def balance(self):
        """> 0: the workshop owes him; < 0: he owes the workshop (advances not recovered yet)."""
        return self.entries_total()

    def entries_total(self):
        from apps.finance.models import Entry
        return Entry.objects.filter(employee=self).aggregate(s=models.Sum('employee_amount'))['s'] or Decimal('0')

    @property
    def pending_advances(self):
        return self.advances.filter(status='pending').aggregate(s=models.Sum('amount'))['s'] or Decimal('0')


class Payslip(WorkshopOwned):
    STATUSES = [('draft', _('مسودة')), ('paid', _('مدفوع')), ('cancelled', _('ملغى'))]
    number = models.PositiveIntegerField()
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='payslips')
    period_start = models.DateField(_('من'))
    period_end = models.DateField(_('إلى'))
    units = models.DecimalField(_('الأيام / الساعات'), max_digits=7, decimal_places=2, null=True, blank=True)
    base_amount = models.DecimalField(_('الأساسي'), max_digits=12, decimal_places=2, default=0)
    bonus = models.DecimalField(_('الحوافز'), max_digits=12, decimal_places=2, default=0)
    deductions = models.DecimalField(_('الخصومات'), max_digits=12, decimal_places=2, default=0)
    advances_deducted = models.DecimalField(_('السلف المخصومة'), max_digits=12, decimal_places=2, default=0)
    cashbox = models.ForeignKey('finance.Cashbox', on_delete=models.PROTECT, related_name='+', verbose_name=_('الخزينة'))
    status = models.CharField(max_length=10, choices=STATUSES, default='draft')
    paid_at = models.DateField(null=True, blank=True)
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    created_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period_end', '-id']
        unique_together = ('workshop', 'number')

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(Payslip, self.workshop)
        super().save(*args, **kwargs)

    @property
    def net(self):
        return self.base_amount + self.bonus - self.deductions - self.advances_deducted

    @property
    def gross(self):
        return self.base_amount + self.bonus


class Advance(WorkshopOwned):
    STATUSES = [('pending', _('قائمة')), ('deducted', _('مخصومة')), ('cancelled', _('ملغاة'))]
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='advances')
    amount = models.DecimalField(_('المبلغ'), max_digits=12, decimal_places=2)
    date = models.DateField(_('التاريخ'))
    cashbox = models.ForeignKey('finance.Cashbox', on_delete=models.PROTECT, related_name='+', verbose_name=_('الخزينة'))
    note = models.CharField(_('ملاحظة'), max_length=200, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default='pending')
    payslip = models.ForeignKey(Payslip, null=True, blank=True, on_delete=models.SET_NULL, related_name='advance_items')
    created_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']


class Incentive(WorkshopOwned):
    KINDS = [('bonus', _('حافز')), ('deduction', _('خصم'))]
    PAYOUTS = [('with_salary', _('مع الراتب')), ('immediate', _('فوري'))]
    STATUSES = [('pending', _('معلّق')), ('paid', _('مدفوع')), ('cancelled', _('ملغى'))]
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='incentives')
    kind = models.CharField(_('النوع'), max_length=10, choices=KINDS, default='bonus')
    amount = models.DecimalField(_('المبلغ'), max_digits=12, decimal_places=2)
    description = models.CharField(_('الوصف'), max_length=200)
    date = models.DateField(_('التاريخ'))
    payout = models.CharField(_('طريقة الصرف'), max_length=12, choices=PAYOUTS, default='with_salary')
    cashbox = models.ForeignKey('finance.Cashbox', null=True, blank=True, on_delete=models.PROTECT, related_name='+',
                                verbose_name=_('الخزينة (للصرف الفوري)'))
    status = models.CharField(max_length=10, choices=STATUSES, default='pending')
    payslip = models.ForeignKey(Payslip, null=True, blank=True, on_delete=models.SET_NULL, related_name='incentive_items')
    created_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
