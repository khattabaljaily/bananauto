from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Payment


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ('amount', 'method', 'cashbox')

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.finance.models import Cashbox
        box = self.fields['cashbox']
        box.queryset = Cashbox.objects.filter(workshop=workshop, is_active=True) if workshop else Cashbox.objects.none()
        box.required = False
        box.empty_label = _('الخزينة: تلقائياً حسب الطريقة')
