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
                return redirect('platform:home' if request.user.is_platform_staff else '/admin/')
            if not request.workshop.is_active and not request.user.is_superuser:
                return render(request, 'suspended.html', status=403)
            if request.user.role not in roles:
                raise PermissionDenied
            return fn(request, *args, **kwargs)
        return wrapper
    return decorate(view) if view else decorate


def platform_required(view=None, perm=None):
    """Platform staff only: superusers, or staff holding ``perm`` (any staff when ``perm`` is None). Workshop users never
    reach these pages. Usable as @platform_required or @platform_required(perm='billing')."""
    def decorate(fn):
        @wraps(fn)
        @login_required
        def wrapper(request, *args, **kwargs):
            u = request.user
            if not u.is_platform_staff or (perm and not u.has_platform_perm(perm)):
                raise PermissionDenied
            return fn(request, *args, **kwargs)
        wrapper.platform_perm = perm
        return wrapper
    return decorate(view) if view else decorate


def superuser_required(view):
    """Platform owner only (managing platform staff)."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_superuser and request.user.workshop_id is None):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper
