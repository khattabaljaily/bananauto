from qa import *
from apps.roadside.models import RoadsideRequest
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh(); v = Vehicle.objects.get(workshop=ws, plate='12345', make='Toyota'); anon = Web(); boss = Web().login('boss','Strong-pass-77')
anon.get(f'/v/{v.token}/sos/'); c,h = anon.post(f'/v/{v.token}/sos/', {'symptoms':'brakes','note':'السيارة لا تدور','lat':'25.3','lng':'51.5','phone':'55222222'}); fresh(); r = RoadsideRequest.objects.filter(workshop=ws).first(); print('sos created', bool(r))
if r:
    n = WorkOrder.objects.filter(workshop=ws).count(); boss.post(f'/roadside/{r.pk}/order/'); boss.post(f'/roadside/{r.pk}/order/'); fresh(); r.refresh_from_db(); print('orders opened (pressed twice)', WorkOrder.objects.filter(workshop=ws).count()-n, 'sos status', r.status)
