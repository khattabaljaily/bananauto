from qa import *
from django.db.models import Sum
ws = Workshop.objects.get(name='ورشة المراجعة'); v = Vehicle.objects.get(workshop=ws); cu = v.customer
boss = Web().login('boss','Strong-pass-77'); desk = Web().login('desk','Strong-pass-77')
def total_cash(): fresh(); return Entry.objects.filter(workshop=ws).aggregate(s=Sum('cash'))['s'] or D(0)
fresh(); print('boxes', [(b.pk,b.kind,b.is_active,str(b.balance)) for b in Cashbox.objects.filter(workshop=ws)])
pk = ServicePackage.objects.filter(workshop=ws).order_by('-pk')[0]
a=total_cash(); desk.post('/customers/packages/sell/', {'package':pk.pk,'customer':cu.pk,'price':'200'}); b=total_cash(); fresh(); buy=PackagePurchase.objects.filter(workshop=ws).order_by('-pk')[0]
desk.post(f'/customers/packages/{buy.pk}/cancel/'); print('advisor sell then cancel: cash', a, '->', b, '->', total_cash())
box = Cashbox.objects.filter(workshop=ws,kind='cash',is_active=True).first()
def mk(path, data):
    w = Web().login('boss','Strong-pass-77'); w.get('/'); return lambda: w.post(path, data)[0]
def emp(name): fresh(); return Employee.objects.get(workshop=ws, name=name)
def bal(e): fresh(); return Entry.objects.filter(employee=e).aggregate(s=Sum('employee_amount'))['s'] or D(0)
t = emp('فني'); o_ = emp('مكتب')
print('== payslips: same employee, same month twice')
def slip(e, base='2500', frm='2026-11-01', to='2026-11-30', **kw):
    d = {'employee':e.pk,'from':frm,'to':to,'base':base,'cashbox':box.pk}; d.update(kw); c,h = boss.post('/staff/payslips/new/', d); fresh(); return c, msgs(h)
for i in range(2):
    c,m = slip(t); s = Payslip.objects.filter(workshop=ws, employee=t).order_by('-pk').first(); print('  create', c, m[:1], 'count', Payslip.objects.filter(employee=t).count())
    boss.post(f'/staff/payslips/{s.pk}/pay/')
a = total_cash(); print('  paid slips for November:', Payslip.objects.filter(employee=t,status='paid').count(), 'balance', bal(t))
print('== 6 simultaneous pay of one draft')
slip(o_, base='3000'); s = Payslip.objects.filter(employee=o_).order_by('-pk')[0]; a = total_cash()
print('  codes', parallel([mk(f'/staff/payslips/{s.pk}/pay/', {}) for _ in range(6)])); print('  cash moved', total_cash()-a, '(expect -3000)')
print('== 6 simultaneous advance submit')
a = total_cash(); print('  codes', parallel([mk('/staff/advances/', {'employee':o_.pk,'amount':'100','cashbox':box.pk,'date':'2026-11-30'}) for _ in range(6)])); print('  advances', Advance.objects.filter(employee=o_,status='pending').count(), 'cash moved', total_cash()-a)
print('== bad values')
for amt in ('NaN','Infinity','-5','0','1e20','99999999999'):
    c,h = boss.post('/staff/advances/', {'employee':o_.pk,'amount':amt,'cashbox':box.pk,'date':'2026-11-30'}); print('  advance', amt, c, msgs(h)[:1])
for amt in ('NaN','Infinity','-5','99999999999'):
    c,m = slip(o_, base=amt, frm='2026-10-01', to='2026-10-31'); print('  payslip base', amt, c, m[:1])
c,h = boss.post('/staff/advances/', {'employee':o_.pk,'amount':'5000000','cashbox':box.pk,'date':'2026-11-30'}); print('  huge advance over cash & salary', c, msgs(h)[:1], 'cash', total_cash())
fresh(); [boss.post(f'/staff/advances/{x.pk}/cancel/') for x in Advance.objects.filter(employee=o_,status='pending')]
print('== delete employee after being paid (history)')
fresh(); [boss.post(f'/staff/payslips/{x.pk}/delete/') for x in Payslip.objects.filter(workshop=ws,status='draft')]
c,h = boss.post(f'/staff/employees/{o_.pk}/delete/'); fresh(); o_.refresh_from_db(); print('  ', msgs(h)[:1], 'deleted', bool(o_.deleted_at))
s = Payslip.objects.filter(employee=o_,status='paid').first(); 
if s:
    a=total_cash(); c,h = boss.post(f'/staff/payslips/{s.pk}/cancel/'); print('  cancel paid slip of DELETED employee: cash', a, '->', total_cash(), 'balance', bal(o_), msgs(h)[:1])
c,h = boss.get(f'/finance/employees/{o_.pk}/'); print('  statement of deleted employee http', c)
print('== reports vs ledger')
c,h = boss.get('/reports/?month=2026-11'); kpi = re.findall(r'<b>([^<]*)</b><span>([^<]*)', h); print('  ', kpi)
c,h = boss.get('/finance/'); print('  finance kpis', re.findall(r'<b>([^<]*)</b><span>\s*([^<]*)', h)[:6])
print('books', [x for x in books(ws)[0] if not x.startswith('stock')])
