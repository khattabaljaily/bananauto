from qa import *
from apps.console.models import PlatformSettings
cfg = PlatformSettings.get(); cfg.signup_open = True; cfg.save()
w = Web(); w.get('/register/')
c, h = w.post('/register/', {'workshop_name': 'ورشة المراجعة', 'username': 'boss', 'phone': '55000001', 'password1': 'Strong-pass-77', 'password2': 'Strong-pass-77'})
fresh(); ws = Workshop.objects.get(name='ورشة المراجعة'); print('register', c, 'approved=', ws.approved)
ws.approved = True; ws.save()   # what the platform owner does from the console
w = Web().login('boss', 'Strong-pass-77')
print('home', w.get('/')[0])
c,h = w.post('/staff/employees/new/', {'name':'مكتب','pay_type':'monthly','rate':'3000','is_active':'on','access':'advisor','username':'desk','password':'Strong-pass-77'}); print('advisor', c, msgs(h))
c,h = w.post('/staff/technicians/new/', {'name':'فني','pay_type':'monthly','rate':'2500','is_active':'on','username':'tech','password':'Strong-pass-77'}); print('tech', c, msgs(h))
c,h = w.post('/inventory/suppliers/new/', {'name':'مورد القطع','phone':'55111111'}); print('supplier', c)
fresh(); sup = Supplier.objects.get(workshop=ws)
for name, qty, cost, price, s in (('فلتر زيت','10','20','35',sup.pk), ('تيل فرامل','4','100','160',sup.pk), ('بطارية','2','250','380','')):
    c,h = w.post('/inventory/new/', {'name':name,'unit':'pc','quantity':qty,'min_quantity':'2','cost':cost,'price':price,'supplier':s}); print('part', c)
c,h = w.post('/customers/new/', {'name':'عميل أول','phone':'55222222'}); print('customer', c)
fresh(); cu = Customer.objects.get(workshop=ws)
c,h = w.post(f'/customers/{cu.pk}/vehicles/new/', {'plate':'12345','make':'Toyota','model':'Camry'}); print('vehicle', c, msgs(h))
fresh(); print('cash', cash(ws)); print('books', books(ws))
print([(p.name, p.quantity, p.cost) for p in Part.objects.filter(workshop=ws)], Vehicle.objects.filter(workshop=ws).count())
