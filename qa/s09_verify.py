from qa import *
from apps.roadside.models import ValetRequest
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
r = ValetRequest.objects.filter(workshop=ws).exclude(order=None).order_by('pk').first()
print('valet order', r.order.number, 'lines:', [(i.description, str(i.unit_price)) for i in r.order.items.all()])
