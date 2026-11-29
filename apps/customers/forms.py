from django import forms
from .models import Customer, Vehicle


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ('name', 'phone', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}


from apps.core.models import PlateStyle
from django.utils.translation import gettext_lazy as _


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ('plate', 'plate_style', 'make', 'model', 'year', 'color', 'vin')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # the plain private plate is the empty choice below ("Private (default)"), so it is not listed twice
        self.fields['plate_style'].queryset = PlateStyle.objects.filter(is_active=True).exclude(code='private')
        self.fields['plate_style'].empty_label = _('خصوصي (الافتراضي)')
