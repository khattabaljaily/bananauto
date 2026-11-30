from django.contrib.auth import login
from django.shortcuts import redirect, render

from .forms import RegisterForm


def register(request):
    from apps.console.models import PlatformSettings
    if not PlatformSettings.get().signup_open:
        return render(request, 'register.html', {'closed': True})
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        from apps.core.mail import send_workshop_mail
        ws = user.workshop
        if ws.approved:
            send_workshop_mail('welcome', ws, date=ws.subscription_ends, days=PlatformSettings.get().trial_days)
        else:
            send_workshop_mail('received', ws)
        login(request, user)
        return redirect('dashboard')
    return render(request, 'register.html', {'form': form})
