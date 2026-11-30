from qa import *
from django.db.models import Sum
ws = Workshop.objects.get(name='ورشة المراجعة'); v = Vehicle.objects.get(workshop=ws); cu = v.customer
boss = Web().login('boss','Strong-pass-77'); desk = Web().login('desk','Strong-pass-77'); tech = Web().login('tech','Strong-pass-77')
fresh(); box = Cashbox.objects.filter(workshop=ws,kind='cash').first(); bank = Cashbox.objects.filter(workshop=ws,kind='bank').first(); sup = Supplier.objects.get(workshop=ws)
def mk(path, data, user='boss'):
    w = Web().login(user,'Strong-pass-77'); w.get('/'); return lambda: w.post(path, data)[0]
print('== expenses')
for a in ('-5','0','abc','nan','inf','0.001','10.555','1e20'):
    n = Expense.objects.filter(workshop=ws).count(); c,h = boss.post('/expenses/', {'category':'rent','amount':a,'date':'2026-11-30','cashbox':box.pk}); fresh()
    e = Expense.objects.filter(workshop=ws).order_by('-pk').first(); added = Expense.objects.filter(workshop=ws).count()-n
    print(f'  {a!r:8} http={c} added={added}', str(e.amount) if added else '', msgs(h)[:1])
c,h = boss.post('/expenses/', {'category':'rent','amount':'999999','date':'2030-01-01','cashbox':box.pk}); print('  future-date over balance: http', c, 'cash now', cash(ws))
fresh(); Expense.objects.filter(workshop=ws).delete()
print('== vouchers')
def vou(kind, amt, **kw):
    d = {'kind':kind,'amount':amt,'date':'2026-11-30','cashbox':box.pk}; d.update(kw); c,h = boss.post('/finance/vouchers/add/', d); return c, msgs(h)[:1]
for a in ('NaN','Infinity','-1','1e20'): print('  income', a, vou('income', a))
b0 = cash(ws); print('  owner_out far over balance', vou('owner_out','500000'), cash(ws))
print('  supplier overpay', vou('supplier_payment','900000', supplier=sup.pk))
fresh(); print('  supplier balance', Entry.objects.filter(supplier=sup).aggregate(s=Sum('supplier_amount'))['s'])
c,h = boss.post('/finance/vouchers/add/', {'kind':'income','amount':'1','date':'2026-11-30','cashbox':box.pk,'next':'https://example.invalid/phish'}, ) if False else (None,'')
boss.req('/finance/vouchers/add/', {'kind':'income','amount':'1','date':'2026-11-30','cashbox':box.pk,'next':'https://example.invalid/phish'}, follow=False); print('  open redirect Location:', boss.last_location)
fresh(); [vv for vv in Voucher.objects.filter(workshop=ws) if boss.post(f'/finance/vouchers/{vv.pk}/cancel/')]
fresh(); box.refresh_from_db(); 
print('== cashbox: change opening balance later / deactivate')
c,h = boss.post('/finance/cashboxes/', {'pk':box.pk,'name':'','kind':'cash','opening_balance':'100000','is_active':'on'}); print('  ', cash(ws), msgs(h)[:1])
c,h = boss.post('/finance/cashboxes/', {'pk':box.pk,'name':'','kind':'bank','opening_balance':'0','is_active':'on'}); fresh(); box.refresh_from_db(); print('  change cash box kind to bank ->', box.kind)
boss.post('/finance/cashboxes/', {'pk':box.pk,'name':'','kind':'cash','opening_balance':'0','is_active':'off'}); fresh(); box.refresh_from_db(); print('  deactivate box with balance ->', box.is_active, 'bal', box.balance)
boss.post('/finance/cashboxes/', {'pk':box.pk,'name':'','kind':'cash','opening_balance':'0','is_active':'on'})
for a in ('NaN','Infinity','-500'):
    c,h = boss.post('/finance/cashboxes/', {'pk':box.pk,'name':'','kind':'cash','opening_balance':a,'is_active':'on'}); print('  opening', a, c)
boss.post('/finance/cashboxes/', {'pk':box.pk,'name':'','kind':'cash','opening_balance':'0','is_active':'on'})
print('== packages')
boss.post('/customers/packages/', {'name':'غسيل','price':'200','sessions':'3','valid_days':'30'}); fresh(); pk = ServicePackage.objects.filter(workshop=ws).order_by('-pk')[0]
for a in ('0','-100','NaN','abc'):
    n = PackagePurchase.objects.filter(workshop=ws).count(); c,h = desk.post('/customers/packages/sell/', {'package':pk.pk,'customer':cu.pk,'price':a}); fresh()
    last = PackagePurchase.objects.filter(workshop=ws).order_by('-pk').first(); print(f'  advisor sells price={a!r} http={c}', 'saved', str(last.price_paid) if PackagePurchase.objects.filter(workshop=ws).count()>n else None)
desk.post('/customers/packages/sell/', {'package':pk.pk,'customer':cu.pk,'price':'200'}); fresh(); buy = PackagePurchase.objects.filter(workshop=ws).order_by('-pk')[0]
b1 = cash(ws); desk.post(f'/customers/packages/{buy.pk}/cancel/'); print('  advisor CANCELS a sale:', b1, '->', cash(ws))
desk.post('/customers/packages/sell/', {'package':pk.pk,'customer':cu.pk,'price':'200'}); fresh(); buy = PackagePurchase.objects.filter(workshop=ws).order_by('-pk')[0]
def order():
    boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'باقة'}); fresh(); return WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
o = order(); boss.post(f'/orders/{o.pk}/packages/{buy.pk}/use/'); fresh(); buy.refresh_from_db(); print('  used -> remaining', buy.remaining)
boss.post(f'/orders/{o.pk}/status/', {'status':'cancelled'}); fresh(); buy.refresh_from_db(); print('  order cancelled -> remaining', buy.remaining, '(expect 3)')
os_ = [order() for _ in range(6)]; fresh(); buy.refresh_from_db(); r0 = buy.remaining
print('  6 simultaneous uses with', r0, 'left', parallel([mk(f'/orders/{x.pk}/packages/{buy.pk}/use/', {}) for x in os_])); fresh(); buy.refresh_from_db()
from apps.customers.models import PackageUse
print('  remaining', buy.remaining, 'total uses recorded', PackageUse.objects.filter(purchase=buy).count(), 'of', pk.sessions)
print('== warranty/role: advisor endpoints on money')
print('books', books(ws))
