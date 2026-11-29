from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Part, Supplier


class PartForm(forms.ModelForm):
    class Meta:
        model = Part
        fields = ('name', 'sku', 'unit', 'supplier', 'quantity', 'min_quantity', 'cost', 'price')

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:   # the quantity of an existing part only ever changes through a stock movement
            del self.fields['quantity']
        else:
            self.fields['quantity'].label = _('الكمية الافتتاحية')
        self.fields['supplier'].queryset = Supplier.objects.filter(workshop=workshop) if workshop else Supplier.objects.none()
        self.fields['supplier'].required = False


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ('name', 'phone', 'notes')
