"""Activity log helper: one line per sensitive action (who, what, on which record)."""
from .models import ActivityLog


def log(request, action, target='', detail=''):
    """Record ``action`` for the request's workshop. Silent no-op for requests without a workshop (platform staff)."""
    ws = getattr(request, 'workshop', None)
    if ws is None:
        return None
    user = request.user if request.user.is_authenticated else None
    return ActivityLog.objects.create(workshop=ws, user=user, action=action[:40], target=str(target)[:120], detail=str(detail)[:300])
