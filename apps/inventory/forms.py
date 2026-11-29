from django import forms
from .models import Part, Supplier


class PartForm(forms.ModelForm):
    class Meta:
        model = Part
        fields = ('name', 'sku', 'supplier', 'quantity', 'min_quantity', 'cost', 'price')

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['supplier'].queryset = Supplier.objects.filter(workshop=workshop) if workshop else Supplier.objects.none()
        self.fields['supplier'].required = False


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ('name', 'phone', 'notes')
