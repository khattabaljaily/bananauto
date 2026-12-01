from django import forms
from django.utils.translation import gettext_lazy as _
from . import matching
from .models import Customer, Vehicle


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ('name', 'phone', 'qid', 'language', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workshop = workshop
        self.fields['language'].required = False
        self.fields['qid'].label = _('الرقم الشخصي QID (اختياري)')
        self.fields['qid'].widget.attrs.update({'inputmode': 'numeric', 'autocomplete': 'off'})
        # a new customer whose name is already registered: saved only after saying it is someone else
        if self.is_bound and not self.instance.pk and workshop and matching.by_name(workshop, self.data.get('name')):
            self.fields['confirm_new'] = forms.BooleanField(required=False, label=_('هو شخص آخر بنفس الاسم، سجّله عميلاً جديداً'))

    def clean(self):
        data = super().clean()
        if 'confirm_new' in self.fields and not data.get('confirm_new'):
            twin = matching.by_name(self.workshop, data.get('name'))
            if twin:
                self.add_error('name', _('يوجد عميل بنفس الاسم «%(n)s» (%(p)s). إن كان هو فافتح ملفه، وإن كان شخصاً آخر فأكّد ذلك بالأسفل.') % {
                    'n': twin[0].name, 'p': twin[0].phone})
        return data

    def clean_qid(self):
        qid = matching.clean_qid(self.cleaned_data.get('qid'))
        if qid is None:
            raise forms.ValidationError(_('الرقم الشخصي أرقام فقط (من %(a)s إلى %(b)s خانة).') % {'a': matching.QID_MIN, 'b': matching.QID_MAX})
        if self.workshop and qid and (not self.instance.pk or 'qid' in self.changed_data):
            other = matching.by_qid(self.workshop, qid, exclude=self.instance.pk)
            if other:
                raise forms.ValidationError(_('هذا الرقم الشخصي مسجل للعميل «%(n)s».') % {'n': other.name})
        return qid

    def clean_language(self):
        return self.cleaned_data.get('language') or self.instance.language

    def clean_phone(self):
        phone = (self.cleaned_data.get('phone') or '').strip()
        if self.workshop and phone and (not self.instance.pk or 'phone' in self.changed_data):
            others = matching.by_phone(self.workshop, phone, exclude=self.instance.pk)
            if others:
                raise forms.ValidationError(_('هذا الرقم مسجل للعميل «%(n)s».') % {'n': others[0].name})
        return phone


from apps.core.models import PlateStyle
from django.utils.translation import gettext_lazy as _


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ('plate', 'plate_style', 'make', 'model', 'year', 'color', 'vin')

    def clean(self):
        data = super().clean()
        plate = (data.get('plate') or '').strip()
        changed = not self.instance.pk or {'plate', 'plate_style'} & set(self.changed_data)
        if self.workshop and plate and changed:
            other = (Vehicle.objects.filter(workshop=self.workshop, plate__iexact=plate, plate_style=data.get('plate_style'))
                     .exclude(pk=self.instance.pk).select_related('customer').first())
            if other:
                self.add_error('plate', _('هذه اللوحة مسجلة لسيارة العميل «%(n)s».') % {'n': other.customer.name})
        return data

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workshop = workshop
        # the plain private plate is the empty choice below ("Private (default)"), so it is not listed twice
        self.fields['plate_style'].queryset = PlateStyle.objects.filter(is_active=True).exclude(code='private')
        self.fields['plate_style'].empty_label = _('خصوصي (الافتراضي)')
