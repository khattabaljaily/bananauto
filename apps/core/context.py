from .models import PlateStyle


def plates(request):
    """Fallback look for vehicles without an explicit plate type."""
    return {'default_plate_style': PlateStyle.objects.filter(code='private').first()}


def nav_counts(request):
    """Badges in the side menu (new booking requests for front-desk roles)."""
    ws = getattr(request, 'workshop', None)
    user = getattr(request, 'user', None)
    if not ws or user.role not in ('owner', 'advisor'):
        return {}
    from apps.customers.models import BookingRequest
    return {'nav_new_bookings': BookingRequest.objects.filter(workshop=ws, handled=False).count()}
