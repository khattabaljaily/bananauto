"""Transparent vehicle health score for the customer's digital car passport."""
from datetime import timedelta

from django.db.models import F, Max, Q
from django.utils import timezone
from django.utils.translation import gettext as _


BAD_POINT, BAD_CAP = 8, 32     # each point the last inspection marked «needs repair», up to the cap
WARN_POINT, WARN_CAP = 3, 12   # each point marked «needs follow-up»
MAX_BAD_LINES = 4


def latest_inspection(vehicle):
    """The inspection that describes the car now: the newest one within a year that is either a delivery check (the car
    left in this state) or belongs to a job still open (so a «needs repair» noted at intake stops counting once the car is delivered)."""
    from apps.workorders.models import Inspection
    since = timezone.now() - timedelta(days=365)
    return (Inspection.objects.filter(order__vehicle=vehicle, updated_at__gte=since)
            .exclude(order__status='cancelled')
            .filter(Q(stage='out') | ~Q(order__status='delivered'))
            .order_by('-updated_at').first())


def vehicle_health(vehicle):
    """Returns (score 5..100, label, [reasons]). Every deduction is shown to the customer."""
    from apps.workorders import inspection as insp
    today = timezone.localdate()
    score, reasons = 100, []
    overdue_date = bool(vehicle.next_service_date and vehicle.next_service_date < today)
    last_km = vehicle.orders.exclude(status='cancelled').aggregate(m=Max('odometer'))['m']
    overdue_km = bool(vehicle.next_service_km and last_km and last_km >= vehicle.next_service_km)
    if overdue_date or overdue_km:
        score -= 25
        reasons.append(_('الصيانة الدورية متأخرة') if overdue_date else _('عدّاد الكيلومترات وصل لموعد الصيانة الدورية'))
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
    ins = latest_inspection(vehicle)
    if ins:
        bad = [c for c, lv in ins.results.items() if lv == 'bad' and c in insp.POINTS]
        warn = [c for c, lv in ins.results.items() if lv == 'warn' and c in insp.POINTS]
        score -= min(len(bad) * BAD_POINT, BAD_CAP) + min(len(warn) * WARN_POINT, WARN_CAP)
        for c in bad[:MAX_BAD_LINES]:
            reasons.append(_('«%(p)s» يحتاج إصلاحاً حسب آخر فحص') % {'p': insp.POINTS[c]})
        if len(bad) > MAX_BAD_LINES:
            reasons.append(_('و%(n)s نقاط أخرى تحتاج إصلاحاً') % {'n': len(bad) - MAX_BAD_LINES})
        if warn:
            reasons.append(_('%(n)s نقاط تحتاج متابعة حسب آخر فحص') % {'n': len(warn)})
    elif not last:
        score -= 15
        reasons.append(_('لم تُفحص السيارة بعد، فالدرجة تقديرية'))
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
