"""Who is asking: the visitor's address as our own proxy saw it."""
from django.conf import settings


def client_ip(request):
    """The address used for sign-in limits and public-form limits.

    Only a header written by our own nginx is trusted (settings.CLIENT_IP_HEADER, e.g. "HTTP_X_REAL_IP"); headers a
    client can send itself (CF-Connecting-IP, X-Forwarded-For) are never read here, or every limit could be dodged by
    sending a new fake address with each request.
    """
    header = getattr(settings, 'CLIENT_IP_HEADER', '')
    value = request.META.get(header, '') if header else ''
    return (value.split(',')[0].strip() or request.META.get('REMOTE_ADDR', ''))[:64]
