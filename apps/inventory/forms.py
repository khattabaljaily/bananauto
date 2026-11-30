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
        self.fields['supplier'].empty_label = _('بدون مورّد')
        self.workshop = workshop
        if self.instance.pk and self.instance.movements.exists():
            del self.fields['cost']      # the average cost comes from purchases; typing over it would revalue the stock silently
        for name in ('quantity', 'min_quantity', 'cost', 'price'):
            if name in self.fields:
                self.fields[name].min_value = 0
                self.fields[name].widget.attrs['min'] = 0

    def clean(self):
        data = super().clean()
        for name in ('quantity', 'min_quantity', 'cost', 'price'):
            if data.get(name) is not None and data[name] < 0:
                self.add_error(name, _('القيمة لا تكون سالبة.'))
        return data

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if self.workshop and Part.objects.filter(workshop=self.workshop, name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_('توجد قطعة بهذا الاسم.'))
        return name


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ('name', 'phone', 'notes')
