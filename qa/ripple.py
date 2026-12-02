"""1.2 ripple: each action alone between two whole-database snapshots (Khattab-Test/tools/dbdiff.py). The tables that
changed must equal the expected-effects list written here BEFORE running; then the undo must bring the books back."""
import io, contextlib, json, sys
from qa import *
from django.utils import timezone
sys.path.insert(0, '/home/khattab/LocalServer/Khattab-Test/tools')
import dbdiff
from django.db.models import Sum
IGN = {'sessions.Session', 'accounts.LoginFailure', 'core.ActivityLog', 'core.FormToken', 'core.Alert'}
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
boss = Web().login('boss', 'Strong-pass-77')
box = Cashbox.objects.get(workshop=ws, kind='cash')
def snapdict():
    fresh(); f = '/tmp/ba_qa/_snap.json'
    with contextlib.redirect_stdout(io.StringIO()): dbdiff.snap(f)
    return json.load(open(f))
def changes(a, b):
    out = {}
    for label in set(a) | set(b):
        if label == '_db' or label in IGN: continue
        ra, rb = a.get(label, {}), b.get(label, {})
        n = sum(k not in ra for k in rb) + sum(k not in rb for k in ra) + sum(k in ra and ra[k] != rb[k] for k in rb)
        if n: out[label] = n
    return out
results = []
def act(name, fn, expected):
    a = snapdict(); fn(); b = snapdict(); got = changes(a, b)
    extra = sorted(set(got) - set(expected)); missing = sorted(set(expected) - set(got))
    ok = not extra and not missing
    results.append((name, ok)); print(('PASS ' if ok else 'FAIL ') + name, '| changed:', got, '| unexpected:', extra, '| missing:', missing, flush=True)
    return got
def newest(m, **kw): fresh(); return m.objects.filter(**kw).order_by('-pk').first()

# a fresh priced order with a part line
cu = Customer.objects.filter(workshop=ws).order_by('pk').first(); v = Vehicle.objects.filter(customer=cu).first()
part = Part.objects.filter(workshop=ws, quantity__gte=3).order_by('pk').first()
act('open order', lambda: boss.post('/orders/new/', {'vehicle': v.pk, 'complaint': 'أثر'}), {'workorders.WorkOrder'})
o = newest(WorkOrder, workshop=ws)
act('add part line', lambda: boss.post(f'/orders/{o.pk}/items/add/', {'kind': 'part', 'part': part.pk, 'description': part.name, 'quantity': '2', 'unit_price': '50'}),
    {'workorders.WorkOrderItem'})
act('add labour line', lambda: boss.post(f'/orders/{o.pk}/items/add/', {'kind': 'labor', 'description': 'عمل', 'quantity': '1', 'unit_price': '100'}),
    {'workorders.WorkOrderItem'})
for s in ('quoted', 'approved'): boss.post(f'/orders/{o.pk}/status/', {'status': s})
q0 = Part.objects.get(pk=part.pk).quantity
act('issue invoice', lambda: boss.post(f'/invoices/from-order/{o.pk}/'), {'billing.Invoice', 'finance.Entry'})
inv = newest(Invoice, workshop=ws)
cash0 = cash(ws)
act('pay 120 cash', lambda: boss.post(f'/invoices/{inv.pk}/pay/', {'amount': '120', 'method': 'cash', 'cashbox': box.pk}),
    {'billing.Payment', 'finance.Entry'})
fresh(); inv.refresh_from_db(); print('   invoice paid', inv.paid, 'balance', inv.balance, 'cash', cash0, '->', cash(ws))
for s in ('in_progress', 'ready'): boss.post(f'/orders/{o.pk}/status/', {'status': s})
act('deliver (stock out)', lambda: boss.post(f'/orders/{o.pk}/status/', {'status': 'delivered'}),
    {'workorders.WorkOrder', 'inventory.StockMovement', 'inventory.Part', 'core.Notification'})
fresh(); print('   part qty', q0, '->', Part.objects.get(pk=part.pk).quantity, '(expect -2)')
pay = newest(Payment, invoice=inv)
act('cancel the payment', lambda: boss.post(f'/invoices/{inv.pk}/payments/{pay.pk}/cancel/', {'reason': 'خطأ'}),
    {'billing.Payment', 'finance.Entry'})
fresh(); inv.refresh_from_db(); print('   after cancel paid', inv.paid, 'cash', cash(ws), '(expect back to', cash0, ')')
act('voucher income 75', lambda: boss.post('/finance/vouchers/add/', {'kind': 'income', 'cashbox': box.pk, 'amount': '75', 'date': timezone.localdate().isoformat(), 'note': 'أثر'}),
    {'finance.Voucher', 'finance.Entry'})
vo = newest(Voucher, workshop=ws)
act('cancel voucher', lambda: boss.post(f'/finance/vouchers/{vo.pk}/cancel/', {'reason': 'خطأ'}), {'finance.Voucher', 'finance.Entry'})
sup = Supplier.objects.filter(workshop=ws).first()
act('direct purchase on account', lambda: boss.post('/inventory/move/', {'kind': 'purchase', 'part': part.pk, 'quantity': '3', 'unit_cost': '20', 'supplier': sup.pk}),
    {'inventory.StockMovement', 'inventory.Part', 'finance.Entry'})
mv = newest(StockMovement, part=part)
act('reverse that purchase', lambda: boss.post(f'/inventory/movements/{mv.pk}/reverse/', {'reason': 'خطأ'}),
    {'inventory.StockMovement', 'inventory.Part', 'finance.Entry'})
act('expense 30', lambda: boss.post('/expenses/', {'category': 'other', 'amount': '30', 'date': timezone.localdate().isoformat(), 'cashbox': box.pk, 'description': 'أثر'}),
    {'core.Expense', 'finance.Entry'})
print('books', books(ws))
print('SUMMARY', sum(ok for _, ok in results), '/', len(results))
