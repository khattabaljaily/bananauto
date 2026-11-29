"""Transparent vehicle health score for the customer's digital car passport."""
from datetime import timedelta

from django.db.models import F, Max, Q
from django.utils import timezone
from django.utils.translation import gettext as _


def vehicle_health(vehicle):
    """Returns (score 5..100, label, [reasons]). Every deduction is shown to the customer."""
    today = timezone.localdate()
    score, reasons = 100, []
    if vehicle.next_service_date and vehicle.next_service_date < today:
        score -= 25
        reasons.append(_('الصيانة الدورية متأخرة'))
    last = vehicle.orders.filter(status='delivered').order_by('-created_at').first()
    if not last:
        score -= 10
        reasons.append(_('لا يوجد سجل صيانة بعد'))
    elif today - last.created_at.date() > timedelta(days=365):
        score -= 15
        reasons.append(_('آخر صيانة قبل أكثر من سنة'))
    open_order = vehicle.orders.exclude(status__in=('delivered', 'cancelled')).order_by('-created_at').first()
    d = open_order.diagnoses.first() if open_order else None
    if d:
        sev = d.result.get('severity')
        if sev == 'stop_driving':
            score -= 40
            reasons.append(_('عطل يمس السلامة قيد المعالجة'))
        elif sev == 'caution':
            score -= 15
            reasons.append(_('عطل يحتاج إصلاحاً قريباً قيد المعالجة'))
    score = max(5, score)
    label = _('ممتازة') if score >= 85 else _('جيدة') if score >= 65 else _('تحتاج انتباهاً') if score >= 40 else _('حرجة')
    return score, label, reasons


# a car counts as "due by mileage" once its last recorded odometer is within this many km of the target
SERVICE_KM_MARGIN = 500


def vehicles_due_for_service(workshop):
    """Cars due by date (within 30 days, or overdue) or by mileage. One definition for the reminders page and the dashboard."""
    from .models import Vehicle
    horizon = timezone.localdate() + timedelta(days=30)
    return (Vehicle.objects.filter(workshop=workshop)
            .annotate(last_km=Max('orders__odometer'))
            .filter(Q(next_service_date__isnull=False, next_service_date__lte=horizon) |
                    Q(next_service_km__isnull=False, last_km__gte=F('next_service_km') - SERVICE_KM_MARGIN)))
