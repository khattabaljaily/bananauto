"""1.3 the same number everywhere: computed from documents, then read from each screen."""
import re
from qa import *
from django.db.models import Sum
from django.utils import timezone
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
boss = Web().login('boss', 'Strong-pass-77')
def txt(h): return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', re.sub(r'<script.*?</script>|<style.*?</style>', '', h, flags=re.S)))
def fmt(x): return f'{x:,.0f}', f'{x:,.2f}', f'{x:.2f}'
invs = [i for i in Invoice.objects.filter(workshop=ws) if getattr(i, 'status', '') != 'void']
recv = sum((i.balance for i in invs if i.balance > 0), D(0))
boxes = {b.kind + str(b.pk): (Entry.objects.filter(cashbox=b).aggregate(s=Sum('cash'))['s'] or D(0)) for b in Cashbox.objects.filter(workshop=ws)}
print('documents: receivables', recv, 'boxes', boxes)
fin = txt(boss.get('/finance/')[1]); dash = txt(boss.get('/')[1])
def show(label, value, page, where):
    hit = [f for f in fmt(value) if f in page]
    print(('ok    ' if hit else 'CHECK ') + f'{label} {value} on {where}: {hit or "not found"}')
show('receivables', recv, fin, '/finance/'); i_=fin.find('مستحق'); print('finance text:', fin[max(0,i_-200):i_+150])
for n, b in boxes.items(): show(f'box {n}', b, fin, '/finance/')
m = timezone.localdate()
coll = Payment.objects.filter(invoice__workshop=ws, paid_at__year=m.year, paid_at__month=m.month)
rep = txt(boss.get(f'/reports/?month={m:%Y-%m}')[1]); print('report text:', rep[rep.find('إجمالي'):rep.find('إجمالي') + 300])
cu = Customer.objects.filter(workshop=ws).order_by('pk').first()
cb = sum((i.balance for i in invs if i.order.customer_id == cu.pk), D(0))
show(f'customer {cu.pk} balance', cb, txt(boss.get(f'/finance/customers/{cu.pk}/')[1]), 'statement')
show(f'customer {cu.pk} balance', cb, txt(boss.get(f'/customers/{cu.pk}/')[1]), 'customer page')
print('dashboard text:', dash[:600])
