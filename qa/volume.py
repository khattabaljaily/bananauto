"""A busy year in one workshop (3,000 orders, ~2,500 invoices), then every main page: time and number of queries."""
import os, sys, time, random
sys.path[:0] = ['/tmp/ba_qa', '/home/khattab/LocalServer/banan/projects/bananauto']
os.environ['DJANGO_SETTINGS_MODULE'] = 'db_settings'
import django; django.setup()
from datetime import timedelta
from django.conf import settings; settings.ALLOWED_HOSTS = ['*']; settings.DEBUG = False
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext, setup_test_environment
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import User
from apps.core.models import Workshop, Expense
from apps.customers.models import Customer, Vehicle
from apps.workorders.models import WorkOrder, WorkOrderItem
from apps.billing.models import Invoice, Payment
from apps.inventory.models import Part, Supplier, move_stock
from apps.finance.services import default_cashbox
setup_test_environment(); R = random.Random(5)
ws = Workshop.objects.filter(name='ورشة الحجم').first()
if not ws:
    t0 = time.time()
    with transaction.atomic():
        ws = Workshop.objects.create(name='ورشة الحجم', approved=True, subscription_ends=timezone.localdate()+timedelta(days=300))
        owner = User.objects.create_user('big', password='Strong-pass-77', workshop=ws, role='owner')
        sup = Supplier.objects.create(workshop=ws, name='s'); box = default_cashbox(ws.pk, 'cash'); box.opening_balance = 100000; box.save()
        parts = [Part.objects.create(workshop=ws, name=f'part {i}', quantity=0, cost=20, price=40, supplier=sup) for i in range(300)]
        for p in parts: move_stock(p, 100, 'purchase', unit_cost=20, supplier=sup, user=owner)
        cars = []
        for i in range(800):
            c = Customer.objects.create(workshop=ws, name=f'customer {i}', phone=f'5{i:07d}')
            cars.append(Vehicle.objects.create(workshop=ws, customer=c, plate=str(100000+i), make='Toyota', model='Camry'))
        for n in range(1, 3001):
            v = R.choice(cars); when = timezone.now()-timedelta(days=R.randint(0, 364))
            st = 'delivered' if n < 2500 else R.choice(['received','quoted','approved','in_progress','ready'])
            o = WorkOrder.objects.create(workshop=ws, number=n, customer=v.customer, vehicle=v, complaint='noise', status=st, delivered_at=when if st=='delivered' else None, stock_deducted=False)
            WorkOrder.objects.filter(pk=o.pk).update(created_at=when)
            WorkOrderItem.objects.create(order=o, kind='labor', description='work', quantity=1, unit_price=R.randint(50,500))
            if st == 'delivered':
                inv = Invoice.objects.create(workshop=ws, order=o, number=n, issued_at=when)
                if R.random() < .85: Payment.objects.create(invoice=inv, amount=inv.total, method='cash', cashbox=box, paid_at=when)
            if n % 4 == 0: Expense.objects.create(workshop=ws, category='rent', amount=10, date=when.date(), cashbox=box)
    print('built in %.0fs' % (time.time()-t0))
cl = Client(); cl.force_login(User.objects.get(username='big'))
cu = Customer.objects.filter(workshop=ws).first(); o = WorkOrder.objects.filter(workshop=ws).order_by('-number').first(); box = default_cashbox(ws.pk,'cash')
pages = [('dashboard',[]),('orders:list',[]),('orders:bays',[]),('orders:quick',[]),('orders:create',[]),('customers:list',[]),('customers:packages',[]),('customers:reminders',[]),('invoices:list',[]),('finance:home',[]),('finance:entries',[]),('finance:cashbox',[box.pk]),('finance:customer',[cu.pk]),('expenses',[]),('reports:overview',[]),('payroll:report',[]),('inventory:list',[]),('inventory:movements',[]),('inventory:report',[]),('inventory:count',[]),('inventory:move',[]),('notifications',[]),('activity',[]),('orders:obd',[]),('search',[])]
print(f'{"page":22}{"status":>7}{"ms":>8}{"queries":>9}{"KB":>8}')
for n, a in pages:
    u = reverse(n, args=a) + ('?q=customer' if n == 'search' else '')
    with CaptureQueriesContext(connection) as q:
        t = time.time(); r = cl.get(u); ms = (time.time()-t)*1000
    print(f'{n:22}{r.status_code:>7}{ms:>8.0f}{len(q):>9}{len(r.content)//1024:>8}')
