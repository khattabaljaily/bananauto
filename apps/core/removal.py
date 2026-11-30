"""Deleting a customer, car, part or supplier that was entered by mistake: only while nothing refers to it. Anything with
history stays, because orders, stock cards and statements must keep reading true."""
from django.utils.translation import gettext as _

from apps.core.errors import BusinessError


def _used(*querysets):
    return any(q.exists() for q in querysets)


def remove(obj):
    from apps.billing.models import Invoice
    from apps.customers.models import BookingRequest, Customer, PackagePurchase, Vehicle
    from apps.finance.models import Entry, Voucher
    from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, StockMovement, Supplier
    from apps.roadside.models import RoadsideRequest, ValetRequest
    from apps.workorders.models import WorkOrder, WorkOrderItem
    if isinstance(obj, Vehicle):
        used = _used(WorkOrder.objects.filter(vehicle=obj), Entry.objects.filter(vehicle=obj), BookingRequest.objects.filter(vehicle=obj),
                     RoadsideRequest.objects.filter(vehicle=obj), ValetRequest.objects.filter(vehicle=obj))
    elif isinstance(obj, Customer):
        cars = obj.vehicles.all()
        used = _used(WorkOrder.objects.filter(customer=obj), PackagePurchase.objects.filter(customer=obj), Entry.objects.filter(customer=obj),
                     Invoice.objects.filter(order__customer=obj), BookingRequest.objects.filter(vehicle__in=cars),
                     RoadsideRequest.objects.filter(vehicle__in=cars), ValetRequest.objects.filter(vehicle__in=cars))
    elif isinstance(obj, Part):   # an opening balance alone is part of the mistaken entry
        used = _used(StockMovement.objects.filter(part=obj).exclude(reason='opening'), WorkOrderItem.objects.filter(part=obj),
                     PurchaseLine.objects.filter(part=obj))
    elif isinstance(obj, Supplier):
        used = _used(StockMovement.objects.filter(supplier=obj), PurchaseOrder.objects.filter(supplier=obj), Entry.objects.filter(supplier=obj),
                     Voucher.objects.filter(supplier=obj))
    else:
        raise TypeError(type(obj))
    if used:
        raise BusinessError(_('لا يمكن الحذف: له سجلات (أوامر أو حركات أو حسابات) يجب أن تبقى.'))
    obj.delete()
