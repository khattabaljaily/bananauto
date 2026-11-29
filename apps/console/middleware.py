"""Platform rules applied to every request of a signed-in workshop user:

- maintenance mode: workshops see a maintenance page (platform staff and public customer pages are not affected);
- expired subscription: during the grace days the workshop can open and print but not save anything; after them every
  page leads to the subscription page until the platform records a payment.

Signing in, the subscription page, support tickets and platform notices stay open in both cases. A platform admin
signed in as the workshop (login as) is never blocked, so they can help.
"""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _

from .models import PlatformSettings
from .services import state

IMPERSONATOR_KEY = 'console_impersonator'
OPEN_PREFIXES = ('/static/', '/media/', '/i18n/', '/logout/', '/login/', '/subscription/', '/support/', '/news/',
                 '/platform/return/', '/sw.js', '/manifest.webmanifest', '/offline/')


def _wants_json(request):
    return (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('Accept', ''))


class PlatformRulesMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.sub_state = None
        ws = getattr(request, 'workshop', None)
        if ws is None or request.session.get(IMPERSONATOR_KEY):
            return self.get_response(request)
        cfg = PlatformSettings.get()
        request.platform_settings = cfg
        request.sub_state = state(ws, grace_days=cfg.grace_days)
        if request.path_info.startswith(OPEN_PREFIXES):
            return self.get_response(request)
        if request.sub_state == 'pending':
            return render(request, 'console/pending.html', {'cfg': cfg}, status=403)
        if cfg.maintenance_mode:
            return render(request, 'console/maintenance.html', {'cfg': cfg}, status=503)
        if request.sub_state == 'locked':
            if _wants_json(request):
                return JsonResponse({'ok': False, 'error': _('انتهى اشتراك الورشة.')}, status=402)
            return redirect('subscription')
        if request.sub_state == 'grace' and request.method not in ('GET', 'HEAD', 'OPTIONS'):
            msg = _('انتهى اشتراك الورشة: يمكنك التصفح والطباعة فقط حتى التجديد.')
            if _wants_json(request):
                return JsonResponse({'ok': False, 'error': msg}, status=402)
            messages.error(request, msg)
            back = request.META.get('HTTP_REFERER', '')
            ok = url_has_allowed_host_and_scheme(back, {request.get_host()}, request.is_secure())
            return redirect(back if ok and back else reverse('subscription'))
        return self.get_response(request)
