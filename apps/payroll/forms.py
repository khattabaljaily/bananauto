from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User

from .models import Employee

ACCESS = [('none', _('بدون دخول للنظام')), ('advisor', _('موظف مكتب (مستقبِل)')), ('technician', _('فني')), ('existing', _('ربط بحساب موجود'))]


class EmployeeForm(forms.ModelForm):
    """The HR file of one person, and (optionally) their sign-in account in the same step: office staff get the front-desk role,
    technicians the technician role (their own «My orders» screen). Money stays in the file; the account only carries the role."""
    access = forms.ChoiceField(label=_('الدخول إلى النظام'), choices=ACCESS, initial='none', widget=forms.RadioSelect)
    username = forms.CharField(label=_('اسم المستخدم'), max_length=150, required=False)
    password = forms.CharField(label=_('كلمة المرور'), required=False, widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}))

    class Meta:
        model = Employee
        fields = ('name', 'job_title', 'phone', 'user', 'pay_type', 'rate', 'hire_date', 'is_active', 'notes')
        widgets = {'hire_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}
        labels = {'user': _('الحساب الموجود')}

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workshop = workshop
        mine = User.objects.filter(workshop=workshop) if workshop else User.objects.none()
        # one employee file per sign-in account
        taken = Employee.objects.filter(user__isnull=False).exclude(pk=self.instance.pk).values_list('user_id', flat=True)
        self.fields['user'].queryset = mine.exclude(pk__in=taken)
        self.fields['user'].required = False
        self.account = self.instance.user if self.instance.pk and self.instance.user_id else None
        self.fixed_owner = bool(self.account and self.account.role == 'owner')
        if self.account:
            # an account already exists: the role can change, the account itself is never dropped from here (suspend it from «Team»)
            self.fields['access'].choices = [c for c in ACCESS if c[0] in ('advisor', 'technician')]
            self.fields['access'].initial = self.account.role if self.account.role in ('advisor', 'technician') else 'advisor'
            self.fields['username'].initial = self.account.username
            self.fields['username'].disabled = True
            self.fields['password'].label = _('كلمة مرور جديدة (اتركها فارغة للإبقاء على الحالية)')
            self.fields.pop('user')
        elif not self.fields['user'].queryset.exists():
            self.fields['access'].choices = [c for c in ACCESS if c[0] != 'existing']

    def clean(self):
        d = super().clean()
        access = d.get('access')
        if self.fixed_owner:
            return d
        if access in ('advisor', 'technician'):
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
        elif access == 'existing' and not d.get('user'):
            self.add_error('user', _('اختر الحساب.'))
        return d

    def apply_access(self, employee):
        """After the file is saved: create / update the sign-in account the form asked for."""
        d, access = self.cleaned_data, self.cleaned_data.get('access')
        if self.fixed_owner:
            return None
        if access in ('advisor', 'technician'):
            user = self.account
            if user is None:
                user = User(workshop=employee.workshop, username=d['username'], role=access)
                user.first_name = employee.name[:150]
                user.phone = employee.phone
                user.set_password(d['password'])
                user.save()
                employee.user = user
                employee.save(update_fields=['user'])
            else:
                changed = []
                if user.role != access:
                    user.role = access
                    changed.append('role')
                if d.get('password'):
                    user.set_password(d['password'])
                    changed.append('password')
                if changed:
                    user.save()
            return user
        return self.account
