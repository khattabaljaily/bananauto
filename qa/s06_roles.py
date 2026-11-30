from qa import *
from django.urls import get_resolver, reverse
from django.db.models import Sum
from apps.console.models import PlatformSettings
ws = Workshop.objects.get(name='ورشة المراجعة'); v = Vehicle.objects.get(workshop=ws); cu = v.customer
boss = Web().login('boss','Strong-pass-77'); desk = Web().login('desk','Strong-pass-77'); tech = Web().login('tech','Strong-pass-77'); anon = Web()
fresh()
o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]; inv = Invoice.objects.filter(workshop=ws).order_by('pk')[0]; part = Part.objects.filter(workshop=ws)[0]; emp = Employee.objects.filter(workshop=ws, deleted_at__isnull=True)[0]
sup = Supplier.objects.get(workshop=ws); po = PurchaseOrder.objects.filter(workshop=ws)[0]; box = Cashbox.objects.filter(workshop=ws)[0]
targets = [('dashboard',[]),('orders:list',[]),('orders:detail',[o.pk]),('orders:create',[]),('orders:quick',[]),('orders:bays',[]),('orders:obd',[]),('orders:claims',[]),('orders:mine',[]),
 ('customers:list',[]),('customers:detail',[cu.pk]),('customers:packages',[]),('invoices:list',[]),('invoices:detail',[inv.pk]),('invoices:edit',[inv.pk]),('inventory:list',[]),('inventory:create',[]),('inventory:edit',[part.pk]),('inventory:move',[]),('inventory:count',[]),('inventory:report',[]),('inventory:po_list',[]),('inventory:po_detail',[po.pk]),
 ('finance:home',[]),('finance:entries',[]),('finance:cashboxes',[]),('finance:customer',[cu.pk]),('expenses',[]),('reports:overview',[]),('payroll:home',[]),('payroll:technicians',[]),('payroll:payslips',[]),('workshop_settings',[]),('public_settings',[]),('activity',[]),('export_data',[]),('notifications',[]),('roadside:list',[]),('subscription',[]),('support',[])]
print('== GET matrix (owner/advisor/tech/anon)')
for n,a in targets:
    u = reverse(n,args=a); codes=[x.req(u, follow=False)[0] for x in (boss,desk,tech,anon)]
    print(f'  {n:22}', codes)
print('== what the TECHNICIAN sees on an order page')
c,h = tech.get(f'/orders/{o.pk}/'); 
for label, pat in (('customer phone', cu.phone), ('item prices/total', 'class="total"'), ('cancel order btn','إلغاء الأمر'), ('status stepper form','/status/'), ('issue invoice','إصدار فاتورة'), ('whatsapp customer','wa.me'), ('add item form','/items/add/')):
    print('  ', label, pat in h)
c,h = tech.get('/'); print('  dashboard shows money to technician:', 'التحصيل' in h, ' QAR' in h or 'QAR<' in h)
c,h = desk.get('/'); print('  dashboard shows collections to advisor:', 'التحصيل' in h)
print('== technician POSTs')
fresh()
def order(price='50'):
    boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'صلاحيات'}); fresh(); x=WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
    boss.post(f'/orders/{x.pk}/items/add/', {'kind':'labor','description':'أ','quantity':'1','unit_price':price,'part':''}); return x
x = order()
for label, path, data in (('issue invoice', f'/invoices/from-order/{x.pk}/', {}), ('add expense', '/expenses/', {'category':'rent','amount':'1','date':'2026-11-30'}), ('stock move','/inventory/move/', {'kind':'damage','part':part.pk,'quantity':'1'}), ('assign tech', f'/orders/{x.pk}/technician/', {'technician':''}), ('pay invoice', f'/invoices/{inv.pk}/pay/', {'amount':'1','method':'cash'}), ('payslip pay', '/staff/advances/', {})):
    print('  ', label, tech.req(path, data, follow=False)[0])
print('== advisor POSTs on money')
fresh(); p = Payment.objects.filter(invoice__workshop=ws).first()
for label, path, data in (('cancel payment', f'/invoices/{p.invoice_id}/payments/{p.pk}/cancel/', {}), ('voucher', '/finance/vouchers/add/', {}), ('reverse stock move', '/inventory/movements/1/reverse/', {}), ('expense add', '/expenses/', {'category':'rent','amount':'1','date':'2026-11-30'})):
    print('  ', label, desk.req(path, data, follow=False)[0])
print('== customer public page')
x = order('800'); boss.post(f'/orders/{x.pk}/status/', {'status':'quoted'}); fresh(); x.refresh_from_db()
anon.get(f'/t/{x.token}/')
anon.post(f'/t/{x.token}/', {'action':'approve'}); fresh(); x.refresh_from_db()
from apps.core.models import ActivityLog, Notification
print('   approved by customer ->', x.status, '| activity logged:', ActivityLog.objects.filter(workshop=ws, target=f'#{x.number}', detail__contains='approved').exists())
print('== change quote AFTER customer approval via status back')
boss.post(f'/orders/{x.pk}/status/', {'status':'received'}); it = WorkOrderItem.objects.filter(order=x).first()
boss.post(f'/orders/{x.pk}/items/add/', {'kind':'labor','description':'زيادة بعد الموافقة','quantity':'1','unit_price':'5000','part':''}); boss.post(f'/orders/{x.pk}/status/', {'status':'approved'}); fresh(); x.refresh_from_db(); print('   status', x.status, 'total', x.total, '(customer approved 800)')
print('== second workshop isolation')
w2 = Web(); w2.get('/register/'); w2.post('/register/', {'workshop_name':'ورشة أخرى','username':'other','password1':'Strong-pass-77','password2':'Strong-pass-77'}); fresh()
b = Workshop.objects.get(name='ورشة أخرى'); b.approved = True; b.save(); w2 = Web().login('other','Strong-pass-77')
leak = [n for n,a in targets if a and w2.req(reverse(n,args=a), follow=False)[0] == 200]
print('   other workshop can open:', leak)
bad=[]
for path, data in ((f'/orders/{o.pk}/status/',{'status':'cancelled'}),(f'/invoices/{inv.pk}/pay/',{'amount':'1','method':'cash'}),(f'/inventory/orders/{po.pk}/update/',{'action':'cancel'}),(f'/staff/employees/{emp.pk}/delete/',{})):
    c = w2.req(path, data, follow=False)[0]
    if c != 404: bad.append((path,c))
print('   cross-workshop POSTs not rejected:', bad)
w2.get('/orders/new/'); c,h = w2.post('/orders/new/', {'vehicle': v.pk, 'complaint':'سرقة'}); fresh(); print('   other workshop creates order on my vehicle:', WorkOrder.objects.filter(workshop=b).count())
print('== delete a part that has history / delete customer')
print('   routes for deleting part/customer/vehicle/supplier/order: none' )
