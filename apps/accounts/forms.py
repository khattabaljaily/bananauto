from datetime import timedelta

from django import forms
from django.utils import timezone
from django.contrib.auth.forms import UserCreationForm

from apps.core.models import Workshop
from .models import User


class RegisterForm(UserCreationForm):
    workshop_name = forms.CharField(label='اسم الورشة', max_length=200)
    phone = forms.CharField(label='الهاتف', max_length=30, required=False)

    class Meta:
        model = User
        fields = ('workshop_name', 'username', 'phone', 'password1', 'password2')

    def save(self, commit=True):
        user = super().save(commit=False)
        ws = Workshop.objects.create(name=self.cleaned_data['workshop_name'], phone=self.cleaned_data['phone'],
                                     plan='trial', subscription_ends=timezone.localdate() + timedelta(days=14))
        user.workshop = ws
        user.role = 'owner'
        user.phone = self.cleaned_data['phone']
        user.save()
        return user


class TeamMemberForm(UserCreationForm):
    class Meta:
        model = User
        fields = ('username', 'first_name', 'phone', 'role', 'password1', 'password2')
