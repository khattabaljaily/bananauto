from django import forms

from apps.accounts.models import User

from .models import Employee


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = ('name', 'job_title', 'phone', 'user', 'pay_type', 'rate', 'hire_date', 'is_active', 'notes')
        widgets = {'hire_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, workshop=None, **kwargs):
        super().__init__(*args, **kwargs)
        mine = User.objects.filter(workshop=workshop) if workshop else User.objects.none()
        # one employee file per sign-in account
        taken = Employee.objects.filter(user__isnull=False).exclude(pk=self.instance.pk).values_list('user_id', flat=True)
        self.fields['user'].queryset = mine.exclude(pk__in=taken)
        self.fields['user'].required = False
