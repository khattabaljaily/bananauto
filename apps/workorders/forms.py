from django import forms

from apps.accounts.models import User
from apps.customers.models import Vehicle
from apps.inventory.models import Part
from .models import WorkOrder, WorkOrderItem
from .zones import clean_zones


class WorkOrderForm(forms.ModelForm):
    vehicle = forms.ModelChoiceField(Vehicle.objects.none(), label='السيارة')
    zones = forms.CharField(required=False, widget=forms.HiddenInput(attrs={'id': 'zones_input'}))

    class Meta:
        model = WorkOrder
        fields = ('vehicle', 'odometer', 'complaint', 'technician')
        widgets = {'complaint': forms.Textarea(attrs={'rows': 3, 'data-voice': '1'})}

    def clean_zones(self):
        return clean_zones(self.cleaned_data.get('zones', ''))

    def save(self, commit=True):
        order = super().save(commit=False)
        order.zones = self.cleaned_data['zones']
        if commit:
            order.save()
        return order

    def __init__(self, *args, workshop, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['vehicle'].queryset = Vehicle.objects.filter(workshop=workshop).select_related('customer')
        self.fields['vehicle'].label_from_instance = lambda v: f'{v.plate} — {v.customer.name}'
        self.fields['technician'].queryset = User.objects.filter(workshop=workshop, is_active=True)
        self.fields['technician'].required = False


class ItemForm(forms.ModelForm):
    """Quote line. Picking a stock part fills description/price/cost from it unless typed."""
    part = forms.ModelChoiceField(Part.objects.none(), required=False, label='من المخزن')

    class Meta:
        model = WorkOrderItem
        fields = ('kind', 'part', 'description', 'quantity', 'unit_price')

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        if workshop:
            self.fields['part'].queryset = Part.objects.filter(workshop=workshop)
        self.fields['description'].required = False
        self.fields['unit_price'].required = False

    def clean(self):
        data = super().clean()
        part = data.get('part')
        if part:
            data['description'] = data.get('description') or part.name
            if data.get('unit_price') in (None, ''):
                data['unit_price'] = part.price
            data['kind'] = 'part'
        elif not data.get('description') or data.get('unit_price') in (None, ''):
            raise forms.ValidationError('اكتب البند والسعر أو اختر قطعة من المخزن.')
        return data

    def save(self, commit=True):
        item = super().save(commit=False)
        item.description = self.cleaned_data['description']
        item.unit_price = self.cleaned_data['unit_price']
        if item.part:
            item.unit_cost = item.part.cost
        if commit:
            item.save()
        return item


class PhotoForm(forms.Form):
    image = forms.ImageField(label='صورة')
    note = forms.CharField(label='ملاحظة', max_length=200, required=False)
