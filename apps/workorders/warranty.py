from datetime import timedelta

from django.utils import timezone

from .models import WorkOrderItem


def active_warranties(vehicle):
    """Delivered lines of this car whose warranty is still running: [(item, ends_on)], soonest-ending first."""
    today = timezone.localdate()
    items = (WorkOrderItem.objects.filter(order__vehicle=vehicle, order__status='delivered', approval='approved', warranty_days__gt=0)
             .select_related('order'))
    out = []
    for i in items:
        start = timezone.localtime(i.order.delivered_at or i.order.updated_at).date()
        end = start + timedelta(days=i.warranty_days)
        if end >= today:
            out.append((i, end))
    return sorted(out, key=lambda t: t[1])
