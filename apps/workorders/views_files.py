"""Files that are not public: handed out only after checking who asks."""
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils.crypto import constant_time_compare

from apps.accounts.perms import has

from .models import Signature

# any screen that shows the signature
SEE_SIGNATURES = ('orders.view', 'claims.view', 'invoices.view')


def _has_customer_link(order, key):
    """``key`` is the secret of a link the customer or the insurer was given for this order."""
    if not key:
        return False
    tokens = [order.token] + [c.token for c in order.claims.all()]
    return any(constant_time_compare(key, t) for t in tokens if t)


def _staff_may(request, order):
    user = request.user
    if not user.is_authenticated or request.workshop is None or order.workshop_id != request.workshop.pk:
        return False
    if user.role == 'technician':
        return order.assignments.filter(user=user).exists()
    return any(has(user, k) for k in SEE_SIGNATURES)


def signature_image(request, pk):
    sig = get_object_or_404(Signature.objects.select_related('order__workshop'), pk=pk)
    order = sig.order
    by_link = order.workshop.is_active and _has_customer_link(order, request.GET.get('k', ''))
    if not (by_link or _staff_may(request, order)):
        raise Http404          # the same answer as for a signature that does not exist
    # one saved before signatures moved is still in media/ until ``secure_uploads --apply`` runs
    storage = sig.image.storage if sig.image.storage.exists(sig.image.name) else default_storage
    if not storage.exists(sig.image.name):
        raise Http404
    response = FileResponse(storage.open(sig.image.name, 'rb'), content_type='image/png')
    response['Cache-Control'] = 'private, no-store'
    return response
