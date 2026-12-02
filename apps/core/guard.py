"""Every request that changes data goes through here (see WriteGuardMiddleware):

1. it runs in one transaction, holding a lock on its workshop, so two requests of the same workshop never interleave
   (no lost stock updates, double receipts, over-payments or clashing document numbers);
2. a form that was already carried out is not carried out again (Enter pressed twice, back and re-send, a retry);
3. a refused business rule (BusinessError) rolls back everything the request did and tells the person why.
"""
import hashlib

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _

from .errors import BusinessError, enforcing

UNSAFE = ('POST', 'PUT', 'PATCH', 'DELETE')
# no data of a workshop changes here, and locking every sign-in behind one row would queue them
OPEN_PATHS = ('/login/', '/logout/', '/password/', '/i18n/', '/' + settings.ADMIN_URL.lstrip('/'))
ONCE_FIELD = '_once'


def no_write_lock(view):
    """For views that wait on an outside service (AI): they must not hold the workshop's lock while waiting."""
    view.no_write_lock = True
    return view


def lock_workshop(workshop_id=None):
    """Queue behind any other writer of this workshop (or of the platform when there is no workshop).
    Must be called inside a transaction."""
    from apps.core.models import Workshop
    if workshop_id:
        Workshop.objects.select_for_update().filter(pk=workshop_id).values_list('pk', flat=True).first()
        return
    from apps.console.models import PlatformSettings
    PlatformSettings.get()
    PlatformSettings.objects.select_for_update().filter(pk=1).values_list('pk', flat=True).first()


def _workshop_of(request, kwargs):
    ws = getattr(request, 'workshop', None)
    if ws:
        return ws.pk
    from apps.billing.models import Invoice
    from apps.core.models import Workshop
    from apps.customers.models import Vehicle
    from apps.workorders.models import WorkOrder
    if kwargs.get('slug'):
        return Workshop.objects.filter(slug=kwargs['slug']).values_list('pk', flat=True).first()
    token = kwargs.get('token')
    if token:   # the customer's public links: queue with the workshop they belong to
        for model in (WorkOrder, Vehicle, Invoice):
            found = model.objects.filter(token=token).values_list('workshop_id', flat=True).first()
            if found:
                return found
    return None


def _once_key(request):
    token = request.POST.get(ONCE_FIELD, '')
    if not token:
        return None
    parts = [token, request.path, str(request.user.pk or '')]
    parts += [f'{k}={v}' for k in sorted(request.POST) if k not in (ONCE_FIELD, 'csrfmiddlewaretoken') for v in request.POST.getlist(k)]
    parts += [f'{k}:{f.name}:{f.size}' for k in sorted(request.FILES) for f in request.FILES.getlist(k)]
    return hashlib.sha256('\x1f'.join(parts).encode()).hexdigest()


def back_url(request, fallback=None):
    url = request.META.get('HTTP_REFERER', '')
    if url and url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure()):
        return url
    return fallback or request.path


def safe_next(request, fallback):
    """The ?next= a form carries, only when it points inside this site."""
    url = request.POST.get('next') or ''
    if url.startswith('/') and url_has_allowed_host_and_scheme(url, {request.get_host()}):
        return url
    return fallback


def _failed(request):
    """True when the view reported an error: nothing was done, so the same form may be sent again."""
    storage = messages.get_messages(request)
    queued = list(getattr(storage, '_queued_messages', []))
    return any(m.level >= messages.ERROR for m in queued)


class WriteGuardMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method not in UNSAFE or request.path.startswith(OPEN_PATHS):
            return None
        from apps.core.models import FormToken
        if getattr(view_func, 'no_write_lock', False):   # no lock, but still never twice
            return self._once_only(request, view_func, view_args, view_kwargs)
        token = enforcing.set(True)
        try:
            with transaction.atomic():
                lock_workshop(_workshop_of(request, view_kwargs))
                key, used = _once_key(request), None
                if key:
                    try:
                        with transaction.atomic():
                            used = FormToken.objects.create(key=key)
                    except IntegrityError:
                        messages.info(request, _('هذه العملية نُفّذت من قبل، ولم تتكرر.'))
                        return HttpResponseRedirect(back_url(request))
                response = view_func(request, *view_args, **view_kwargs)
                if used and (response.status_code >= 400 or _failed(request)):
                    used.delete()
                return response
        except BusinessError as exc:
            messages.error(request, str(exc))
            return HttpResponseRedirect(back_url(request))
        finally:
            enforcing.reset(token)

    def _once_only(self, request, view_func, view_args, view_kwargs):
        from apps.core.models import FormToken
        key, used = _once_key(request), None
        if key:
            try:
                with transaction.atomic():
                    used = FormToken.objects.create(key=key)
            except IntegrityError:
                messages.info(request, _('هذه العملية نُفّذت من قبل، ولم تتكرر.'))
                return HttpResponseRedirect(back_url(request))
        try:
            response = view_func(request, *view_args, **view_kwargs)
        except Exception:
            if used:
                used.delete()
            raise
        if used and (response.status_code >= 400 or _failed(request)):
            used.delete()
        return response
