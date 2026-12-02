"""3.4 actions inside a page: the key is checked on the server, and what it hides is not in the HTML."""
import re
from qa import *
from apps.accounts import perms
from apps.accounts.models import LoginFailure
LoginFailure.objects.all().delete()
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
pm = User.objects.get(username='pm'); web = Web().login('pm', 'Strong-pass-77')
def setp(keys): User.objects.filter(pk=pm.pk).update(workshop_perms=sorted(keys)); fresh()
def res(n, ok, ev): print(('PASS ' if ok else 'FAIL ') + n + ' :: ' + str(ev)[:250], flush=True)
def text(h): return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', re.sub(r'<script.*?</script>|<style.*?</style>', '', h, flags=re.S)))

# parts.cost: cost hidden in lists, history, report; cannot be typed on create/edit
part = Part.objects.filter(workshop=ws, cost__gt=0).order_by('pk').first()
cost_txt = f'{part.cost:,.2f}'.rstrip('0').rstrip('.'), f'{part.cost:.2f}'
setp({'parts.view', 'parts.add', 'parts.edit', 'stock.view', 'stock.report', 'po.view'})
leaks = []
for p in ('/inventory/', f'/inventory/{part.pk}/history/', '/inventory/movements/', '/inventory/report/'):
    c, h = web.get(p)
    if c == 200 and re.search(r'(تكلفة|متوسط الشراء|قيمة المخزون|Average cost|Cost\b)', text(h)): leaks.append((p, 'cost label'))
res('without parts.cost: no cost column/value in stock pages', not leaks, leaks)
c, h = web.post(f'/inventory/{part.pk}/edit/', {'name': part.name, 'sku': part.sku or '', 'unit': part.unit, 'supplier': part.supplier_id or '',
                                                 'quantity': '999', 'min_quantity': '1', 'cost': '0.5', 'price': '9999'})
fresh(); p2 = Part.objects.get(pk=part.pk)
res('without parts.cost/price/opening: edit cannot change cost, price, quantity', (p2.cost, p2.price, p2.quantity) == (part.cost, part.price, part.quantity),
    ((part.cost, part.price, part.quantity), (p2.cost, p2.price, p2.quantity)))
n = Part.objects.filter(workshop=ws).count()
web.post('/inventory/new/', {'name': 'بلا تكلفة', 'unit': 'pc', 'quantity': '50', 'min_quantity': '0', 'cost': '7', 'price': '9', 'supplier': ''}); fresh()
np_ = Part.objects.filter(workshop=ws, name='بلا تكلفة').first()
res('without parts.opening: new part cannot bring opening stock', not np_ or np_.quantity == 0, np_ and (np_.quantity, np_.cost, np_.price))

# orders.item_price: line price comes from the part / zero, not from the request
o = WorkOrder.objects.filter(workshop=ws, status='received').order_by('-pk').first()
setp({'orders.view', 'orders.items'})
web.post(f'/orders/{o.pk}/items/add/', {'kind': 'labor', 'description': 'سعر محظور', 'quantity': '1', 'unit_price': '777', 'part': ''}); fresh()
it = o.items.filter(description='سعر محظور').first()
res('without orders.item_price: typed price ignored', not it or it.unit_price != 777, it and it.unit_price)

# staff.salary: wages hidden; cannot change rate
setp({'staff.view', 'staff.edit'})
e = Employee.objects.filter(workshop=ws, rate__gt=0).order_by('pk').first()
c, h = web.get('/staff/employees/'); c2, h2 = web.get(f'/staff/employees/{e.pk}/edit/')
rate = f'{e.rate:,.0f}'
res('without staff.salary: rate not shown in staff list / form', rate not in text(h) and f'value="{e.rate}' not in h2 and 'name="rate"' not in h2, (c, c2, rate in text(h)))
web.post(f'/staff/employees/{e.pk}/edit/', {'name': e.name, 'job_title': e.job_title or '', 'phone': e.phone or '', 'pay_type': 'daily', 'rate': '1', 'is_active': 'on'}); fresh()
e2 = Employee.objects.get(pk=e.pk); res('without staff.salary: rate unchanged by direct POST', (e2.rate, e2.pay_type) == (e.rate, e.pay_type), (e.rate, e2.rate, e2.pay_type))

# dashboard.money
setp({'orders.view'}); h = web.get('/')[1]
res('without dashboard.money: no collections/receivables on home', not re.search(r'المحصّل|المستحقات|مستحق|Collected|Receivable', text(h)), re.findall(r'المحصّل[^ ]*|مستحق[^ ]*', text(h))[:3])

# packages.price
from apps.customers.models import ServicePackage, PackagePurchase
pk_ = ServicePackage.objects.filter(workshop=ws, is_active=True).first(); cu = Customer.objects.filter(workshop=ws).first()
box = Cashbox.objects.get(workshop=ws, kind='cash')
if pk_:
    setp({'packages.view', 'packages.sell'}); n0 = PackagePurchase.objects.filter(workshop=ws).count()
    web.post('/customers/packages/sell/', {'package': pk_.pk, 'customer': cu.pk, 'vehicle': Vehicle.objects.filter(customer=cu).first().pk, 'price': '1', 'cashbox': box.pk, 'method': 'cash'})
    fresh(); last = PackagePurchase.objects.filter(workshop=ws).order_by('-pk').first()
    res('without packages.price: sold at the package price', PackagePurchase.objects.filter(workshop=ws).count() == n0 or last.price == pk_.price, (pk_.price, last.price if last else None))
# technician: prices / phones on his order page
tech = Web().login('tech', 'Strong-pass-77'); to = WorkOrder.objects.filter(workshop=ws, assignments__user__username='tech').exclude(status__in=('delivered', 'cancelled')).order_by('-pk').first()
if to:
    h = tech.get(f'/orders/{to.pk}/')[1]; t = text(h); ph = to.customer.phone
    res('technician: no customer phone, no prices on his order', ph not in t and not re.search(r'الإجمالي|Total|QAR|ر\.ق', t), (ph in t, re.findall(r'الإجمالي|QAR', t)[:2]))
setp([])
