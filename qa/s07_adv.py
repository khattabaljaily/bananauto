from qa import *
from django.urls import reverse
ws = Workshop.objects.get(name='ورشة المراجعة')
boss = Web().login('boss','Strong-pass-77')
boss.post('/staff/employees/new/', {'name':'مكتب2','pay_type':'monthly','rate':'3000','is_active':'on','access':'advisor','username':'desk2','password':'Strong-pass-77'})
desk = Web().login('desk2','Strong-pass-77'); fresh()
o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]; inv = Invoice.objects.filter(workshop=ws).order_by('pk')[0]; part = Part.objects.filter(workshop=ws)[0]; po = PurchaseOrder.objects.filter(workshop=ws)[0]; cu=Customer.objects.filter(workshop=ws)[0]
for n,a in [('dashboard',[]),('orders:detail',[o.pk]),('orders:mine',[]),('customers:packages',[]),('invoices:edit',[inv.pk]),('inventory:edit',[part.pk]),('inventory:move',[]),('inventory:count',[]),('inventory:po_detail',[po.pk]),('finance:home',[]),('finance:customer',[cu.pk]),('expenses',[]),('reports:overview',[]),('payroll:home',[]),('workshop_settings',[]),('activity',[]),('export_data',[]),('notifications',[])]:
    print(f'  {n:22}', desk.req(reverse(n,args=a), follow=False)[0])
p = Payment.objects.filter(invoice__workshop=ws).first()
for label, path in (('cancel payment', f'/invoices/{p.invoice_id}/payments/{p.pk}/cancel/'), ('voucher', '/finance/vouchers/add/'), ('reverse stock move', f'/inventory/movements/{StockMovement.objects.filter(part__workshop=ws)[0].pk}/reverse/'), ('expense add', '/expenses/')):
    print('  POST', label, desk.req(path, {}, follow=False)[0])
c,h = desk.get('/'); print('  advisor dashboard shows collections:', 'التحصيل' in h)
print('== advisor can edit an invoice (price down)')
boss.post('/orders/new/', {'vehicle': Vehicle.objects.get(workshop=ws).pk, 'complaint':'تعديل'}); fresh(); x=WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
boss.post(f'/orders/{x.pk}/items/add/', {'kind':'labor','description':'عمل','quantity':'1','unit_price':'900','part':''}); approve(boss,x); desk.post(f'/invoices/from-order/{x.pk}/'); fresh(); i=Invoice.objects.get(order=x); it=x.items.get()
desk.post(f'/invoices/{i.pk}/edit/', {f'q_{it.pk}':'1', f'p_{it.pk}':'1', 'discount':'0','reason':'تخفيض','new-kind':'labor','new-quantity':'1','new-unit_price':''}); fresh(); print('  invoice total 900 ->', Invoice.objects.get(pk=i.pk).total)
print('== disabled / deleted account with open session')
tw = Web().login('tech','Strong-pass-77'); fresh(); t = User.objects.get(username='tech')
boss.post(f'/staff/accounts/{t.pk}/toggle/'); print('  suspended tech open session ->', tw.req('/', follow=False)[0]); boss.post(f'/staff/accounts/{t.pk}/toggle/')
print('== login brute force'); codes=set()
for i_ in range(25):
    a=Web(); a.get('/login/'); codes.add(a.req('/login/',{'username':'boss','password':f'bad{i_}'},follow=False)[0])
print('  25 wrong passwords ->', codes, '| correct still works:', Web().login('boss','Strong-pass-77').req('/',follow=False)[0])
