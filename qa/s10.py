import json
from qa import *
from django.db.models import Sum
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
boss = Web().login('boss','Strong-pass-77'); box = Cashbox.objects.filter(workshop=ws, kind='cash', is_active=True).first()
def flow(m):
    c,h = boss.get(f'/finance/?month={m}'); x = re.search(r'<span>مصروف</span>\s*<b[^>]*>([^<]*)', h); return x.group(1) if x else None
print('before: Oct', flow('2026-10'), 'Nov', flow('2026-11'))
boss.post('/expenses/', {'category':'rent','amount':'800','date':'2026-10-15','cashbox':box.pk}); fresh(); e = Expense.objects.filter(workshop=ws, amount=800).get()
print('added Oct expense: Oct', flow('2026-10'), 'Nov', flow('2026-11'))
boss.post(f'/expenses/{e.pk}/delete/'); print('deleted it today:  Oct', flow('2026-10'), 'Nov', flow('2026-11'))
def rep(m):
    c,h = boss.get(f'/reports/?month={m}'); return {k.strip():v for v,k in re.findall(r'<b>([^<]*)</b><span>([^<]*)', h)}
print('reports Oct expenses:', rep('2026-10').get('المصروفات ·'))
a = rep('2026-11'); part = Part.objects.get(workshop=ws, name='بطارية'); boss.post('/inventory/move/', {'kind':'damage','part':part.pk,'quantity':'2'}); b = rep('2026-11')
print('damage of 2 batteries (cost 500): net profit before', a.get('صافي الربح'), 'after', b.get('صافي الربح'))
json.dump({'session': next(c.value for c in boss.jar if c.name=='bananauto_session')}, open('/tmp/ba_qa/theme.json','w'))
