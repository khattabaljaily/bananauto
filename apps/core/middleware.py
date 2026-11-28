import zoneinfo

from django.utils import timezone


class WorkshopMiddleware:
    """Attach the logged-in user's workshop to the request and use its timezone."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        ws = user.workshop if user and user.is_authenticated else None
        request.workshop = ws
        try:
            timezone.activate(zoneinfo.ZoneInfo(ws.timezone)) if ws else timezone.deactivate()
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            timezone.deactivate()
        return self.get_response(request)
