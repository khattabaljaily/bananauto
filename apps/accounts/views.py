from django.contrib import messages
from django.contrib.auth import login
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.audit import log as audit
from apps.core.decorators import workshop_required

from . import perms
from .forms import RegisterForm
from .models import User


def register(request):
    from apps.console.models import PlatformSettings
    if request.user.is_authenticated:
        return redirect('dashboard')        # already signed in: registering again from here makes no sense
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


@workshop_required
def permissions(request):
    """Who may do what: the admins and employees on one side, the sections of the system in menu order on the other."""
    people = list(User.objects.filter(workshop=request.workshop, role__in=User.OFFICE_ROLES)
                  .exclude(username__startswith=User.DELETED_PREFIX).order_by('role', 'first_name', 'username'))
    for u in people:
        u.editable = perms.can_manage(request.user, u)
        u.count = len(set(u.workshop_perms or []) & set(perms.ALL_KEYS))
    chosen = request.POST.get('u') or request.GET.get('u') or ''
    person = None
    if chosen:
        person = get_object_or_404(User, pk=chosen if chosen.isdigit() else 0, workshop=request.workshop,
                                   role__in=User.OFFICE_ROLES, pk__in=[u.pk for u in people])
        person = next(u for u in people if u.pk == person.pk)
    if request.method == 'POST':
        if person is None or not person.editable:
            raise PermissionDenied
        level = request.POST.get('level')
        before = set(person.workshop_perms or [])
        person.workshop_perms = perms.clean_grant(request.user, request.POST.getlist('perm'))
        if level in User.OFFICE_ROLES:
            person.role = level
        person.save(update_fields=['workshop_perms', 'role'])
        added, removed = set(person.workshop_perms) - before, before - set(person.workshop_perms)
        changes = [f'+{k}' for k in sorted(added)] + [f'-{k}' for k in sorted(removed)]
        line = f'{person.get_role_display()} · +{len(added)} -{len(removed)}:'
        while True:                                  # as many log lines as it takes: a long change is never cut off
            while changes and len(line) + len(changes[0]) < 299:
                line += ' ' + changes.pop(0)
            audit(request, 'perms_save', person.display_name(), line)
            if not changes:
                break
            line = f'{person.get_role_display()}:'
        messages.success(request, _('حُفظت صلاحيات «%(n)s».') % {'n': person.display_name()})
        return redirect(f"{reverse('permissions')}?u={person.pk}")
    sections = []
    if person:
        held, mine = set(person.workshop_perms or []), set(perms.grantable(request.user))
        for s in perms.SECTIONS:
            sections.append({'key': s['key'], 'name': s['name'], 'rows': [
                {'key': k, 'label': label, 'on': k in held, 'locked': not person.editable or k not in mine}
                for k, label in s['perms']]})
    return render(request, 'accounts/permissions.html', {
        'people': people, 'person': person, 'sections': sections, 'total': len(perms.ALL_KEYS),
        'levels': [(code, label) for code, label in User.ROLES if code in User.OFFICE_ROLES]})
