import json
from qa import *
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh(); b = json.load(open('/tmp/ba_qa/dbl_before.json'))
inv = Invoice.objects.get(pk=b['inv']); part = Part.objects.get(pk=b['part'])
print('payments recorded:', [str(p.amount) for p in inv.payments.all()], '(2 deliberate scenarios, one payment each expected)')
print('stock movements added:', part.movements.count()-b['part_moves'], '(expect 1)')
print('expenses added:', Expense.objects.filter(workshop=ws).count()-b['exp'], '(expect 1)')
