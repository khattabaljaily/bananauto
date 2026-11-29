"""Keep the ledger in step with every money document, whichever screen (or script) changed it."""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.billing.models import Invoice, Payment
from apps.core.models import Expense
from apps.customers.models import PackagePurchase
from apps.inventory.models import PurchaseOrder, StockMovement
from apps.payroll.models import Advance, Incentive, Payslip
from apps.workorders.models import WorkOrder, WorkOrderItem

from . import services
from .models import Cashbox, Voucher

DOCS = {Invoice: 'invoice', Payment: 'payment', Expense: 'expense', PackagePurchase: 'package', PurchaseOrder: 'po',
        Cashbox: 'cashbox', Voucher: 'voucher', Advance: 'advance', Incentive: 'incentive', Payslip: 'payslip'}


def _saved(sender, instance, raw=False, **kw):
    if not raw:
        services.sync_obj(instance)


def _deleted(sender, instance, **kw):
    if services.suppressed.get():     # a whole workshop is being deleted: nothing to keep in step
        return
    services.reverse_all(f'{DOCS[sender]}:{instance.pk}')


for model in DOCS:
    post_save.connect(_saved, sender=model, dispatch_uid=f'finance_save_{model.__name__}')
    post_delete.connect(_deleted, sender=model, dispatch_uid=f'finance_delete_{model.__name__}')


def _invoice_of(order_id):
    return Invoice.objects.filter(order_id=order_id).select_related('order').first()


@receiver([post_save, post_delete], sender=WorkOrderItem, dispatch_uid='finance_item')
def item_changed(sender, instance, raw=False, **kw):
    """Invoice totals come from the order's items: a line added, edited or removed after invoicing re-posts it."""
    if raw or services.suppressed.get():
        return
    inv = _invoice_of(instance.order_id)
    if inv:
        services.sync_obj(inv)


@receiver(post_save, sender=WorkOrder, dispatch_uid='finance_order')
def order_changed(sender, instance, raw=False, **kw):
    """Cancelling an invoiced order reverses its invoice (and un-cancelling re-posts it)."""
    if raw or services.suppressed.get():
        return
    inv = _invoice_of(instance.pk)
    if inv:
        services.sync_obj(inv)


@receiver(post_save, sender=StockMovement, dispatch_uid='finance_stock_movement')
def movement_created(sender, instance, created=False, raw=False, **kw):
    """Purchases, receipts and supplier returns move money; every other movement is stock only."""
    if created and not raw:
        services.post_movement(instance)
