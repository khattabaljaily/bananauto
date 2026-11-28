"""Transparent vehicle health score for the customer's digital car passport."""
from datetime import timedelta

from django.utils import timezone


def vehicle_health(vehicle):
    """Returns (score 5..100, label, [reasons]). Every deduction is shown to the customer."""
    today = timezone.localdate()
    score, reasons = 100, []
    if vehicle.next_service_date and vehicle.next_service_date < today:
        score -= 25
        reasons.append('الصيانة الدورية متأخرة')
    last = vehicle.orders.filter(status='delivered').order_by('-created_at').first()
    if not last:
        score -= 10
        reasons.append('لا يوجد سجل صيانة بعد')
    elif today - last.created_at.date() > timedelta(days=365):
        score -= 15
        reasons.append('آخر صيانة قبل أكثر من سنة')
    open_order = vehicle.orders.exclude(status__in=('delivered', 'cancelled')).order_by('-created_at').first()
    d = open_order.diagnoses.first() if open_order else None
    if d:
        sev = d.result.get('severity')
        if sev == 'stop_driving':
            score -= 40
            reasons.append('عطل يمس السلامة قيد المعالجة')
        elif sev == 'caution':
            score -= 15
            reasons.append('عطل يحتاج إصلاحاً قريباً قيد المعالجة')
    score = max(5, score)
    label = 'ممتازة' if score >= 85 else 'جيدة' if score >= 65 else 'تحتاج انتباهاً' if score >= 40 else 'حرجة'
    return score, label, reasons
