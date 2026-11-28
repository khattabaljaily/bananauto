from django import forms
from .models import Part


class PartForm(forms.ModelForm):
    class Meta:
        model = Part
        fields = ('name', 'sku', 'quantity', 'min_quantity', 'cost', 'price')
