from django.contrib import admin
from .models import AiRequest, OrderPhoto, Diagnosis, WorkOrder, WorkOrderItem

admin.site.register(WorkOrder)
admin.site.register(WorkOrderItem)
admin.site.register(Diagnosis)
admin.site.register(OrderPhoto)
admin.site.register(AiRequest)
