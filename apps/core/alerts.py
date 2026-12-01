"""In-app alerts for staff (the bell in the top bar)."""
from django.http import JsonResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.accounts.perms import has
from .decorators import workshop_required
from .models import Alert

DROPDOWN = 8


def on_note(note):
    """A note on an order: a technician's note goes to the office (owner / front desk); an office note goes to the
    order's technician. Never to the person who wrote it."""
    order, author = note.order, note.user
    if author is None:
        return
    if author.role == 'technician':
        office = User.objects.filter(workshop=order.workshop, is_active=True, role__in=('owner',) + User.OFFICE_ROLES)
        to = User.objects.filter(pk__in=[u.pk for u in office if has(u, 'orders.view')])
    else:
        to = User.objects.filter(assignments__order=order, is_active=True)
    Alert.objects.bulk_create(
        [Alert(workshop=order.workshop, user=u, kind='note', order=order, actor=author.display_name(), text=note.text[:300])
         for u in to.exclude(pk=author.pk)])


def seen_order(user, order):
    """Opening the order is reading its alerts."""
    Alert.objects.filter(user=user, order=order, is_read=False).update(is_read=True)


def _mine(request):
    return Alert.objects.filter(user=request.user, workshop=request.workshop).select_related('order')


@workshop_required
def api(request):
    items = list(_mine(request)[:DROPDOWN])
    return JsonResponse({'unread': _mine(request).filter(is_read=False).count(), 'items': [
        {'id': a.pk, 'title': a.title, 'text': a.text, 'read': a.is_read, 'link': a.link,
         'time': timezone.localtime(a.created_at).strftime('%Y-%m-%d %H:%M')} for a in items]})


@workshop_required
def open_alert(request, pk):
    a = get_object_or_404(_mine(request), pk=pk)
    if not a.is_read:
        a.is_read = True
        a.save(update_fields=['is_read'])
    return redirect(a.link)


@workshop_required
@require_POST
def read_all(request):
    _mine(request).filter(is_read=False).update(is_read=True)
    if request.headers.get('X-Requested-With') == 'fetch':
        return JsonResponse({'ok': True})
    return redirect('alerts')


@workshop_required
def page(request):
    items = list(_mine(request)[:200])
    return render(request, 'core/alerts.html', {'items': items, 'unread': sum(1 for a in items if not a.is_read)})
