from qa import *
from apps.accounts.models import LoginFailure
from apps.console.models import SubscriptionPayment
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); v = Vehicle.objects.get(workshop=ws, plate='12345', make='Toyota'); fresh()
emp = Employee.objects.filter(workshop=ws, deleted_at__isnull=True)[0]; box = Cashbox.objects.filter(workshop=ws,kind='cash').first()
boss = Web().login('boss','Strong-pass-77'); root = Web().login('root','Strong-pass-77'); approve
boss.post('/finance/vouchers/add/', {'kind':'income','amount':'20000','date':'2026-11-30','cashbox':box.pk})
def six(user, path, data):
    ws_ = []
    w = Web().login(user,'Strong-pass-77'); w.get('/')
    return parallel([(lambda: w.post(path, data)[0]) for _ in range(6)])
def count(m, **kw): fresh(); return m.objects.filter(**kw).count()
for label, user, path, data, model in (
  ('advance','boss','/staff/advances/',{'employee':emp.pk,'amount':'10','cashbox':box.pk,'date':'2026-11-30','_once':'k-adv'}, Advance),
  ('expense','boss','/expenses/',{'category':'rent','amount':'5','date':'2026-11-30','cashbox':box.pk,'_once':'k-exp'}, Expense),
  ('subscription','root','/platform/payments/new/',{'workshop':ws.pk,'amount':'300','months':'1','currency':'QAR','method':'bank','paid_on':'2026-11-30','reference':'','note':'','_once':'k-sub'}, SubscriptionPayment)):
    n = count(model); codes = six(user, path, data); print(label, codes, 'added', count(model)-n)
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'once'}); fresh(); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
boss.post(f'/orders/{o.pk}/items/add/', {'kind':'labor','description':'خ','quantity':'1','unit_price':'1000','part':''}); approve(boss,o); boss.post(f'/invoices/from-order/{o.pk}/'); fresh(); inv = Invoice.objects.get(order=o)
print('partial pay', six('boss', f'/invoices/{inv.pk}/pay/', {'amount':'300','method':'cash','_once':'k-pay'}), 'payments', count(Payment, invoice=inv))
print('books', books(ws))
