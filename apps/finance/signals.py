"""Keep the ledger in step with every money document, whichever screen (or script) changed it."""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.billing.models import Invoice, Payment
from apps.core.models import Expense
from apps.customers.models import PackagePurchase
from apps.inventory.models import PurchaseLine, PurchaseOrder
from apps.workorders.models import WorkOrder, WorkOrderItem

from . import services
from .models import Cashbox, Voucher

DOCS = {Invoice: 'invoice', Payment: 'payment', Expense: 'expense', PackagePurchase: 'package', PurchaseOrder: 'po',
        Cashbox: 'cashbox', Voucher: 'voucher'}


def _saved(sender, instance, raw=False, **kw):
    if not raw:
        services.sync_obj(instance)


def _deleted(sender, instance, **kw):
    services.reverse_all(f'{DOCS[sender]}:{instance.pk}')


for model in DOCS:
    post_save.connect(_saved, sender=model, dispatch_uid=f'finance_save_{model.__name__}')
    post_delete.connect(_deleted, sender=model, dispatch_uid=f'finance_delete_{model.__name__}')


def _invoice_of(order_id):
    return Invoice.objects.filter(order_id=order_id).select_related('order').first()


@receiver([post_save, post_delete], sender=WorkOrderItem, dispatch_uid='finance_item')
def item_changed(sender, instance, raw=False, **kw):
    """Invoice totals come from the order's items: a line added, edited or removed after invoicing re-posts it."""
    if raw:
        return
    inv = _invoice_of(instance.order_id)
    if inv:
        services.sync_obj(inv)


@receiver(post_save, sender=WorkOrder, dispatch_uid='finance_order')
def order_changed(sender, instance, raw=False, **kw):
    """Cancelling an invoiced order reverses its invoice (and un-cancelling re-posts it)."""
    if raw:
        return
    inv = _invoice_of(instance.pk)
    if inv:
        services.sync_obj(inv)


@receiver([post_save, post_delete], sender=PurchaseLine, dispatch_uid='finance_po_line')
def po_line_changed(sender, instance, raw=False, **kw):
    if raw:
        return
    po = PurchaseOrder.objects.filter(pk=instance.po_id, status='received').first()
    if po:
        services.sync_obj(po)
