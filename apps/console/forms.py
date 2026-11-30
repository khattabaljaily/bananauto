from datetime import timedelta

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User
from apps.core.models import CURRENCIES, TIMEZONES, Workshop
from .models import Broadcast, PlatformSettings, SubscriptionPayment, TicketMessage, QuoteRequest
from .perms import PERMS

DATE = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


class WorkshopEditForm(forms.ModelForm):
    class Meta:
        model = Workshop
        fields = ('name', 'phone', 'subscription_ends', 'ai_monthly_limit', 'is_active', 'notes')
        widgets = {'subscription_ends': DATE, 'notes': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'subscription_ends': _('عادةً تتغير وحدها عند تسجيل دفعة. عدّلها يدوياً للتصحيح فقط.')}


class WorkshopCreateForm(forms.Form):
    name = forms.CharField(label=_('اسم الورشة'), max_length=200)
    phone = forms.CharField(label=_('هاتف الورشة'), max_length=30, required=False)
    currency = forms.ChoiceField(label=_('العملة'), choices=CURRENCIES, initial='QAR')
    timezone = forms.ChoiceField(label=_('المنطقة الزمنية'), choices=TIMEZONES, initial='Asia/Qatar')
    owner_name = forms.CharField(label=_('اسم المالك'), max_length=150)
    username = forms.CharField(label=_('اسم دخول المالك'), max_length=150, help_text=_('بالإنجليزية، بدون مسافات.'))
    password = forms.CharField(label=_('كلمة المرور'), widget=forms.PasswordInput(render_value=True), min_length=6)
    trial_days = forms.IntegerField(label=_('أيام التجربة'), min_value=0, max_value=365, initial=14,
                                    help_text=_('0 = بدون تجربة (سجّل دفعة بعد الإنشاء).'))

    def clean_username(self):
        u = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError(_('اسم الدخول مستخدم من قبل.'))
        return u

    def save(self):
        d = self.cleaned_data
        ws = Workshop.objects.create(name=d['name'], phone=d['phone'], currency=d['currency'], timezone=d['timezone'],
                                     subscription_ends=timezone.localdate() + timedelta(days=d['trial_days']))
        User.objects.create_user(d['username'], password=d['password'], first_name=d['owner_name'], workshop=ws, role='owner', phone=d['phone'])
        return ws


class PaymentForm(forms.ModelForm):
    workshop = forms.ModelChoiceField(label=_('الورشة'), queryset=Workshop.objects.order_by('name'))
    months = forms.IntegerField(label=_('عدد الأشهر'), min_value=1, max_value=36, initial=1)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['workshop'].empty_label = _('اختر الورشة')

    class Meta:
        model = SubscriptionPayment
        fields = ('workshop', 'amount', 'currency', 'months', 'method', 'paid_on', 'reference', 'note')
        widgets = {'paid_on': DATE}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['paid_on'].initial = timezone.localdate()

    def clean_amount(self):
        a = self.cleaned_data['amount']
        if a <= 0:
            raise forms.ValidationError(_('المبلغ يجب أن يكون أكبر من صفر. للتمديد المجاني استخدم «تمديد» من صفحة الورشة.'))
        return a


class VoidForm(forms.Form):
    reason = forms.CharField(label=_('سبب الإلغاء'), max_length=200)


class LoginAsForm(forms.Form):
    password = forms.CharField(label=_('كلمة مرورك (للتأكيد)'), widget=forms.PasswordInput)


def _check_image(f):
    if f and f.size > 5 * 1024 * 1024:
        raise forms.ValidationError(_('الصورة أكبر من 5 ميجابايت.'))
    return f


class TicketForm(forms.Form):
    subject = forms.CharField(label=_('الموضوع'), max_length=150)
    body = forms.CharField(label=_('اشرح المشكلة أو الطلب'), widget=forms.Textarea(attrs={'rows': 5}))
    image = forms.ImageField(label=_('صورة الشاشة (اختياري)'), required=False)

    def clean_image(self):
        return _check_image(self.cleaned_data.get('image'))


class ReplyForm(forms.ModelForm):
    class Meta:
        model = TicketMessage
        fields = ('body', 'image')
        labels = {'body': _('الرد')}
        widgets = {'body': forms.Textarea(attrs={'rows': 4})}

    def clean_image(self):
        return _check_image(self.cleaned_data.get('image'))


class BroadcastForm(forms.ModelForm):
    workshops = forms.ModelMultipleChoiceField(label=_('الورش'), queryset=Workshop.objects.filter(is_active=True).order_by('name'),
                                               required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Broadcast
        fields = ('title', 'body', 'level', 'audience', 'workshops')
        widgets = {'body': forms.Textarea(attrs={'rows': 5})}

    def clean(self):
        d = super().clean()
        if d.get('audience') == 'selected' and not d.get('workshops'):
            self.add_error('workshops', _('اختر ورشة واحدة على الأقل.'))
        return d

    def recipients(self):
        d = self.cleaned_data
        active = Workshop.objects.filter(is_active=True)
        if d['audience'] == 'selected':
            return list(d['workshops'])
        if d['audience'] == 'expiring':
            today = timezone.localdate()
            return list(active.filter(subscription_ends__gte=today, subscription_ends__lte=today + timedelta(days=7)))
        return list(active)


class SettingsForm(forms.ModelForm):
    class Meta:
        model = PlatformSettings
        fields = ('signup_open', 'signup_approval', 'trial_days', 'grace_days', 'maintenance_mode', 'maintenance_message',
                  'announcement_active', 'announcement_text', 'announcement_kind', 'contact_whatsapp', 'contact_email')


class StaffForm(forms.ModelForm):
    perms = forms.MultipleChoiceField(label=_('الأقسام المسموحة'), choices=PERMS, widget=forms.CheckboxSelectMultiple, required=False)
    password = forms.CharField(label=_('كلمة المرور'), widget=forms.PasswordInput, required=False,
                               help_text=_('اتركها فارغة للإبقاء على كلمة المرور الحالية.'))

    class Meta:
        model = User
        fields = ('first_name', 'username', 'email', 'phone', 'is_active')
        labels = {'first_name': _('الاسم'), 'username': _('اسم الدخول'), 'is_active': _('نشط')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].required = True
        if self.instance.pk:
            self.fields['perms'].initial = self.instance.platform_perms
        else:
            self.fields['password'].required = True
            self.fields['password'].help_text = ''

    def clean_password(self):
        p = self.cleaned_data.get('password')
        if p:
            validate_password(p, self.instance)
        return p

    def clean(self):
        d = super().clean()
        if not d.get('perms'):
            self.add_error('perms', _('اختر قسماً واحداً على الأقل.'))
        return d

    def save(self, commit=True):
        u = super().save(commit=False)
        u.workshop = None
        u.is_staff = False      # the Django admin stays for the platform owner only
        u.platform_perms = list(self.cleaned_data['perms'])
        if self.cleaned_data.get('password'):
            u.set_password(self.cleaned_data['password'])
        if commit:
            u.save()
        return u


class QuoteForm(forms.ModelForm):
    website = forms.CharField(required=False, widget=forms.HiddenInput)   # honeypot: people never fill it

    class Meta:
        model = QuoteRequest
        fields = ('name', 'workshop_name', 'phone', 'city', 'message')
        widgets = {'message': forms.Textarea(attrs={'rows': 4})}


class DeleteWorkshopForm(forms.Form):
    name = forms.CharField(label=_('اكتب اسم الورشة للتأكيد'), max_length=200)
    password = forms.CharField(label=_('كلمة مرور السوبر يوزر'), widget=forms.PasswordInput)
