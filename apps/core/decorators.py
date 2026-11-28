from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

ALL = ('owner', 'advisor', 'technician')
STAFF = ('owner', 'advisor')   # front desk: customers, invoices, stock
OWNER = ('owner',)


def workshop_required(view=None, roles=ALL):
    """Login + workshop membership + role check. Usable as @workshop_required or @workshop_required(roles=STAFF)."""
    def decorate(fn):
        @wraps(fn)
        @login_required
        def wrapper(request, *args, **kwargs):
            if request.workshop is None:
                return redirect('platform:home' if request.user.is_superuser else '/admin/')
            if not request.workshop.is_active and not request.user.is_superuser:
                return render(request, 'suspended.html', status=403)
            if request.user.role not in roles:
                raise PermissionDenied
            return fn(request, *args, **kwargs)
        return wrapper
    return decorate(view) if view else decorate


def platform_required(view):
    """Platform owner only (Django superuser). Tenant staff never reach these pages."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper
