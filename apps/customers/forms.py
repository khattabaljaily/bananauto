from django import forms
from django.utils.translation import gettext_lazy as _
from .models import Customer, Vehicle


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ('name', 'phone', 'language', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workshop = workshop
        self.fields['language'].required = False

    def clean_language(self):
        return self.cleaned_data.get('language') or self.instance.language

    def clean_phone(self):
        phone = (self.cleaned_data.get('phone') or '').strip()
        if self.workshop and phone and (not self.instance.pk or 'phone' in self.changed_data):
            other = Customer.objects.filter(workshop=self.workshop, phone=phone).exclude(pk=self.instance.pk).first()
            if other:
                raise forms.ValidationError(_('هذا الرقم مسجل للعميل «%(n)s».') % {'n': other.name})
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
