from .models import PlateStyle


def plates(request):
    """Fallback look for vehicles without an explicit plate type."""
    return {'default_plate_style': PlateStyle.objects.filter(code='private').first()}


def alerts_unread(request):
    ws, user = getattr(request, 'workshop', None), getattr(request, 'user', None)
    if not ws or not getattr(user, 'is_authenticated', False):
        return {}
    from .models import Alert
    return {'alerts_unread': Alert.objects.filter(user=user, workshop=ws, is_read=False).count()}


def nav_counts(request):
    """Badges in the side menu (new booking requests for front-desk roles)."""
    ws = getattr(request, 'workshop', None)
    user = getattr(request, 'user', None)
    if not ws or user.role not in ('owner', 'advisor'):
        return {}
    from django.db.models import F
    from apps.customers.models import BookingRequest
    from apps.inventory.models import Part
    from apps.roadside.models import RoadsideRequest, ValetRequest
    from .models import Notification
    ctx = {'nav_new_bookings': BookingRequest.objects.filter(workshop=ws, handled=False).count(),
            'nav_low_stock': Part.objects.filter(workshop=ws, quantity__lte=F('min_quantity')).count(),
            'nav_sos': RoadsideRequest.objects.filter(workshop=ws, status='new').count(),
            'nav_valet': ValetRequest.objects.filter(workshop=ws, status='new').count(),
            'nav_notif': Notification.objects.filter(workshop=ws, status='pending').count()}
    ctx['nav_group_cust'] = ctx['nav_new_bookings'] + ctx['nav_notif']
    return ctx
