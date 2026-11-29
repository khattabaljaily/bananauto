from datetime import timedelta

from django import forms
from django.utils import timezone
from django.contrib.auth.forms import PasswordResetForm, UserCreationForm
from django.db.models import Q

from apps.core.models import Workshop
from .models import User
from django.utils.translation import gettext_lazy as _


class RegisterForm(UserCreationForm):
    workshop_name = forms.CharField(label=_('اسم الورشة'), max_length=200)
    phone = forms.CharField(label=_('الهاتف'), max_length=30, required=False)
    email = forms.EmailField(label=_('البريد الإلكتروني'), required=False,
                             help_text=_('اختياري، لاستقبال رسائل الحساب (الاستلام والتفعيل) واستعادة كلمة المرور إذا نسيتها.'))

    class Meta:
        model = User
        fields = ('workshop_name', 'username', 'phone', 'email', 'password1', 'password2')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].help_text = _('بالإنجليزية، بدون مسافات.')
        self.fields['password1'].help_text = _('٦ أحرف على الأقل.')
        self.fields['password2'].help_text = ''

    def save(self, commit=True):
        user = super().save(commit=False)
        from apps.console.models import PlatformSettings
        cfg = PlatformSettings.get()
        ws = Workshop.objects.create(name=self.cleaned_data['workshop_name'], phone=self.cleaned_data['phone'],
                                     approved=not cfg.signup_approval,
                                     subscription_ends=timezone.localdate() + timedelta(days=cfg.trial_days))
        user.workshop = ws
        user.role = 'owner'
        user.phone = self.cleaned_data['phone']
        user.email = self.cleaned_data.get('email', '')
        user.save()
        return user


class TeamMemberForm(UserCreationForm):
    class Meta:
        model = User
        fields = ('username', 'first_name', 'phone', 'role', 'password1', 'password2')


class ResetRequestForm(PasswordResetForm):
    """Reset by username or e-mail; the link always goes to the address saved on the account."""
    email = forms.CharField(label=_('اسم المستخدم أو البريد الإلكتروني'), max_length=254)

    def get_users(self, identifier):
        identifier = (identifier or '').strip()
        users = User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier), is_active=True)
        return (u for u in users if u.email and u.has_usable_password())
