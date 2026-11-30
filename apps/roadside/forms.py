from django import forms
from django.utils.translation import gettext_lazy as _

from .models import SYMPTOMS


class SosForm(forms.Form):
    symptoms = forms.MultipleChoiceField(choices=SYMPTOMS, required=False, widget=forms.CheckboxSelectMultiple)
    note = forms.CharField(max_length=400, required=False)
    phone = forms.CharField(max_length=30, required=False)
    lat = forms.FloatField(required=False, min_value=-90, max_value=90)
    lng = forms.FloatField(required=False, min_value=-180, max_value=180)
    accuracy = forms.IntegerField(required=False, min_value=0, max_value=1_000_000)
    manual = forms.BooleanField(required=False)      # the pin was placed by hand on the map

    def clean(self):
        d = super().clean()
        if (d.get('lat') is None) != (d.get('lng') is None):  # a half-sent position is worse than none
            d['lat'] = d['lng'] = None
        if d.get('lat') is None:
            d['manual'] = False
        if d.get('manual'):
            d['accuracy'] = None                         # a hand-placed pin has no GPS accuracy
        if not d.get('symptoms') and not (d.get('note') or '').strip():
            raise forms.ValidationError(_('اختر العَرَض أو اكتب وصفاً للمشكلة.'))
        return d


class ValetForm(forms.Form):
    kind = forms.ChoiceField(choices=[('pickup', _('استلام السيارة من العميل')), ('delivery', _('توصيل السيارة للعميل'))])
    address = forms.CharField(max_length=300)
    preferred_at = forms.DateTimeField(input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M'])
    note = forms.CharField(max_length=300, required=False)
    phone = forms.CharField(max_length=30, required=False)
    lat = forms.FloatField(required=False, min_value=-90, max_value=90)
    lng = forms.FloatField(required=False, min_value=-180, max_value=180)

    def clean(self):
        d = super().clean()
        if (d.get('lat') is None) != (d.get('lng') is None):
            d['lat'] = d['lng'] = None
        return d
