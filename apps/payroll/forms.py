from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User

from .models import Employee

ACCESS = [('none', _('بدون دخول للنظام')), ('advisor', _('يدخل بحساب موظف مكتب'))]


class EmployeeForm(forms.ModelForm):
    """The HR file of an office employee and (optionally) their front-desk sign-in account in the same step.
    Money stays in the file; the account only carries the role."""
    role = 'advisor'
    access = forms.ChoiceField(label=_('الدخول إلى النظام'), choices=ACCESS, initial='none', widget=forms.RadioSelect)
    username = forms.CharField(label=_('اسم المستخدم'), max_length=150, required=False)
    password = forms.CharField(label=_('كلمة المرور'), required=False, widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}))

    class Meta:
        model = Employee
        fields = ('name', 'job_title', 'phone', 'pay_type', 'rate', 'hire_date', 'is_active', 'notes')
        widgets = {'hire_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        # `account`: an existing sign-in account that has no file yet
        self.account = self.instance.user if self.instance.pk and self.instance.user_id else account
        self.fixed_owner = bool(self.account and self.account.role == 'owner')
        if self.account:
            # the account is never dropped from here (it can be suspended)
            self.fields.pop('access')
            self.fields['username'].initial = self.account.username
            self.fields['username'].disabled = True
            self.fields['password'].label = _('كلمة مرور جديدة (اتركها فارغة للإبقاء على الحالية)')

    def wants_account(self, data):
        return bool(self.account) or data.get('access') == self.role

    def clean(self):
        d = super().clean()
        if self.fixed_owner or not self.wants_account(d):
            return d
        username = (d.get('username') or '').strip()
        password = d.get('password') or ''
        if not self.account:
            if not username:
                self.add_error('username', _('اكتب اسم المستخدم.'))
            elif User.objects.filter(username__iexact=username).exists():
                self.add_error('username', _('اسم المستخدم مستخدم، اختر غيره.'))
            if not password:
                self.add_error('password', _('اكتب كلمة مرور.'))
        if password:
            try:
                password_validation.validate_password(password)
            except ValidationError as exc:
                self.add_error('password', exc)
        d['username'] = username
        return d

    def apply_access(self, employee):
        """After the file is saved: create / update the sign-in account the form asked for."""
        d, user = self.cleaned_data, self.account
        if self.fixed_owner or not self.wants_account(d):
            return user
        if user is None:
            user = User(workshop=employee.workshop, username=d['username'], role=self.role)
            user.first_name = employee.name[:150]
            user.phone = employee.phone
            user.set_password(d['password'])
            user.save()
        elif d.get('password'):
            user.set_password(d['password'])
            user.save(update_fields=['password'])
        if employee.user_id != user.pk:
            employee.user = user
            employee.save(update_fields=['user'])
        return user


class TechnicianForm(EmployeeForm):
    """A technician always signs in (their own «My orders» screen), so there is nothing to choose."""
    role = 'technician'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop('access', None)

    def wants_account(self, data):
        return True
