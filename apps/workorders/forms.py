from django import forms

from apps.accounts.models import User
from apps.customers.models import Vehicle
from apps.inventory.models import Part
from .models import OrderPhoto, OrderTechnician, WorkOrder, WorkOrderItem
from .zones import clean_zones
from django.utils.translation import gettext_lazy as _


class WorkOrderForm(forms.ModelForm):
    vehicle = forms.ModelChoiceField(Vehicle.objects.none(), label=_('السيارة'))
    zones = forms.CharField(required=False, widget=forms.HiddenInput(attrs={'id': 'zones_input'}))
    technicians = forms.ModelMultipleChoiceField(User.objects.none(), required=False, label=_('الفنيون'),
                                                 widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = WorkOrder
        fields = ('vehicle', 'odometer', 'complaint')
        widgets = {'complaint': forms.Textarea(attrs={'rows': 3, 'data-voice': '1'})}

    def clean_zones(self):
        return clean_zones(self.cleaned_data.get('zones', ''))

    def save(self, commit=True):
        order = super().save(commit=False)
        order.zones = self.cleaned_data['zones']
        if commit:
            order.save()
            self.save_team(order)
        return order

    def save_team(self, order):
        for user in self.cleaned_data.get('technicians', ()):
            OrderTechnician.objects.get_or_create(order=order, user=user)

    def __init__(self, *args, workshop, can_assign=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['vehicle'].queryset = Vehicle.objects.filter(workshop=workshop).select_related('customer')
        self.fields['vehicle'].label_from_instance = lambda v: f'{v.plate} — {v.customer.name}'
        self.fields['technicians'].queryset = User.objects.filter(workshop=workshop, role='technician', is_active=True).order_by('first_name', 'username')
        self.fields['technicians'].label_from_instance = lambda u: u.display_name()
        self.fields['vehicle'].empty_label = _('اختر السيارة')
        if not can_assign:
            del self.fields['technicians']


class ItemForm(forms.ModelForm):
    """Quote line. Picking a stock part fills description/price/cost from it unless typed."""
    # one box does both jobs: type a free item, or pick a stock part by name; the hidden ``part`` follows the box
    # (static/js/itemfield.js), and clean() links an exact stock name even when JavaScript did not
    part = forms.ModelChoiceField(Part.objects.none(), required=False, label=_('من المخزن'), widget=forms.HiddenInput)

    class Meta:
        model = WorkOrderItem
        fields = ('kind', 'part', 'description', 'quantity', 'unit_price', 'warranty_days')

    def __init__(self, *args, workshop=None, priced=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.priced = priced     # False: no typed prices, only stock parts at their stock price
        if workshop:
            self.fields['part'].queryset = Part.objects.filter(workshop=workshop)
        self.fields['description'].required = False
        self.fields['unit_price'].required = False
        self.fields['warranty_days'].required = False
        self.fields['warranty_days'].initial = None  # empty box with the "Warranty (days)" hint instead of a bare 0
        self.workshop = workshop
        self.fields['description'].widget.attrs.update({'placeholder': _('ابحث في المخزن أو اكتب بنداً / أجرة'), 'data-if': 'desc', 'autocomplete': 'off'})
        self.fields['quantity'].widget.attrs['placeholder'] = _('الكمية')
        self.fields['unit_price'].widget.attrs.update({'placeholder': _('سعر الوحدة'), 'data-if': 'price'})
        self.fields['kind'].widget.attrs['data-if'] = 'kind'
        self.fields['part'].widget.attrs['data-if'] = 'part'
        self.fields['warranty_days'].widget.attrs.update({'placeholder': '0', 'min': 0})
        if not priced:      # shown (it fills from the stock part) but not typed
            self.fields['unit_price'].widget.attrs['readonly'] = True

    def clean_quantity(self):
        q = self.cleaned_data.get('quantity')
        if q is None or q <= 0:
            raise forms.ValidationError(_('الكمية يجب أن تكون أكبر من صفر.'))
        return q

    def clean_unit_price(self):
        price = self.cleaned_data.get('unit_price')
        if price is not None and price < 0:
            raise forms.ValidationError(_('السعر لا يكون سالباً.'))
        return price

    def clean_warranty_days(self):
        return self.cleaned_data.get('warranty_days') or 0

    def clean(self):
        data = super().clean()
        part = data.get('part')
        typed = (data.get('description') or '').strip()
        if not part and typed and self.workshop:   # the typed name is exactly a stock part: it is that part
            part = data['part'] = Part.objects.filter(workshop=self.workshop, name__iexact=typed).first()
        if part:
            data['description'] = data.get('description') or part.name
            if data.get('unit_price') in (None, '') or not self.priced:
                data['unit_price'] = part.price
            data['kind'] = 'part'
        elif not self.priced:
            raise forms.ValidationError(_('تحديد الأسعار ليس من صلاحيتك: اختر قطعة من المخزن.'))
        elif not data.get('description') or data.get('unit_price') in (None, ''):
            raise forms.ValidationError(_('اكتب البند والسعر أو اختر قطعة من المخزن.'))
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


class ExtraItemForm(ItemForm):
    """Extra work found during the repair: needs the customer's approval; may point at one of the order's photos."""
    photo = forms.ModelChoiceField(OrderPhoto.objects.none(), required=False, label=_('صورة توضيحية'))

    class Meta(ItemForm.Meta):
        fields = ItemForm.Meta.fields + ('photo',)

    def __init__(self, *args, order=None, **kwargs):
        super().__init__(*args, **kwargs)
        if order is not None:
            self.fields['photo'].queryset = order.photos.all()
            self.fields['photo'].label_from_instance = lambda p: p.note or f'#{p.pk}'
        self.fields['photo'].empty_label = _('بدون صورة')


class PhotoForm(forms.Form):
    image = forms.ImageField(label=_('صورة'), widget=forms.ClearableFileInput(attrs={'accept': 'image/*'}))
    stage = forms.ChoiceField(label=_('المرحلة'), choices=OrderPhoto.STAGES, required=False)
    public = forms.BooleanField(label=_('أظهرها للعميل في صفحة المتابعة'), required=False)
    note = forms.CharField(label=_('ملاحظة'), max_length=200, required=False,
                           widget=forms.TextInput(attrs={'placeholder': _('ملاحظة على الصورة (اختياري)')}))
