from django.contrib import admin
from .models import Part, PurchaseOrder, StockMovement, Supplier

admin.site.register(Part)
admin.site.register(StockMovement)
admin.site.register(Supplier)
admin.site.register(PurchaseOrder)
