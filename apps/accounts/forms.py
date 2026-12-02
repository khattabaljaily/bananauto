from datetime import timedelta

from django import forms
from django.utils import timezone
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, SetPasswordForm, UserCreationForm
from django.db.models import Q

from apps.core.models import Workshop
from apps.core.net import client_ip   # only a header our own proxy writes is trusted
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
        self.fields['password1'].help_text = _('8 أحرف على الأقل، وليست أرقاماً فقط ولا كلمة شائعة.')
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


LOCK_MINUTES = 15
MAX_RESET_MAILS = 3      # per account in LOCK_MINUTES, so nobody can flood an owner's mailbox
RESET_MARK = 'reset-mail'   # LoginFailure rows with this «address» count mails sent; no sign-in comes from it
MAX_PER_ACCOUNT = 5      # wrong passwords for one username from one address
MAX_PER_ADDRESS = 30     # wrong passwords from one address, whatever the username (a workshop shares one address)
MAX_PER_ACCOUNT_ANYWHERE = 20   # wrong passwords for one username from all addresses together (guessing from many machines)


class SignInForm(AuthenticationForm):
    def clean(self):
        from .models import LoginFailure
        username = (self.cleaned_data.get('username') or '').strip().lower()[:150]
        ip = client_ip(self.request)
        recent = LoginFailure.objects.filter(at__gte=timezone.now() - timedelta(minutes=LOCK_MINUTES), ip=ip)
        anywhere = LoginFailure.objects.filter(at__gte=timezone.now() - timedelta(minutes=LOCK_MINUTES), username=username)
        anywhere = anywhere.exclude(ip=RESET_MARK)
        if (recent.filter(username=username).count() >= MAX_PER_ACCOUNT or recent.count() >= MAX_PER_ADDRESS
                or anywhere.count() >= MAX_PER_ACCOUNT_ANYWHERE):
            raise forms.ValidationError(_('محاولات خاطئة كثيرة. انتظر %(m)s دقيقة ثم حاول، أو استعد كلمة المرور.') % {'m': LOCK_MINUTES})
        try:
            data = super().clean()
        except forms.ValidationError:
            LoginFailure.objects.create(username=username, ip=ip)
            raise
        recent.filter(username=username).delete()
        return data


class ResetRequestForm(PasswordResetForm):
    """Reset by username or e-mail; the link always goes to the address saved on the account."""
    email = forms.CharField(label=_('اسم المستخدم أو البريد الإلكتروني'), max_length=254)

    def get_users(self, identifier):
        identifier = (identifier or '').strip()
        users = User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier), is_active=True)
        return (u for u in users if u.email and u.has_usable_password() and self._may_mail(u))

    @staticmethod
    def _may_mail(user):
        """Counts the mail about to be sent. Over the limit nothing is sent and the page answers the same as always."""
        from .models import LoginFailure
        name = user.get_username().lower()[:150]
        since = timezone.now() - timedelta(minutes=LOCK_MINUTES)
        if LoginFailure.objects.filter(username=name, ip=RESET_MARK, at__gte=since).count() >= MAX_RESET_MAILS:
            return False
        LoginFailure.objects.create(username=name, ip=RESET_MARK)
        return True


class NewPasswordForm(SetPasswordForm):
    """The password chosen through the reset link. It also lifts the wrong-password wait on this account."""

    def save(self, commit=True):
        from .models import LoginFailure
        user = super().save(commit)
        if commit:
            LoginFailure.objects.filter(username=user.get_username().lower()[:150]).delete()
        return user
