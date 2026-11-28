from django.contrib.auth import login
from django.shortcuts import redirect, render

from .forms import RegisterForm


def register(request):
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.save())
        return redirect('dashboard')
    return render(request, 'register.html', {'form': form})


from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from apps.core.decorators import OWNER, workshop_required
from .forms import TeamMemberForm
from .models import User
from django.utils.translation import gettext as _


@workshop_required(roles=OWNER)
def team(request):
    return render(request, 'team/list.html', {'members': User.objects.filter(workshop=request.workshop)})


@workshop_required(roles=OWNER)
def team_add(request):
    form = TeamMemberForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        u = form.save(commit=False)
        u.workshop = request.workshop
        u.save()
        return redirect('team')
    return render(request, 'form.html', {'form': form, 'title': _('مستخدم جديد')})


@workshop_required(roles=OWNER)
@require_POST
def team_toggle(request, pk):
    u = get_object_or_404(User, pk=pk, workshop=request.workshop)
    if u.pk != request.user.pk:   # never lock yourself out
        u.is_active = not u.is_active
        u.save(update_fields=['is_active'])
    return redirect('team')
