"""Customer message outbox. Messages are prepared automatically (status changes, extra-work approvals, SOS updates)
and the front desk sends them with one click through WhatsApp click-to-chat; nothing leaves the system by itself."""
from .models import Notification


def enqueue(workshop, phone, text, kind, order=None):
    """Queue one message. A still-pending message of the same kind for the same order is refreshed instead of duplicated."""
    if not workshop.queue_notifications or not (phone or '').strip():
        return None
    existing = Notification.objects.filter(workshop=workshop, order=order, kind=kind, status='pending').first()
    if existing:
        existing.text, existing.phone = text, phone
        existing.save(update_fields=['text', 'phone'])
        return existing
    return Notification.objects.create(workshop=workshop, phone=phone, text=text, kind=kind, order=order)
