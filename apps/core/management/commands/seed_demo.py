"""Fill one workshop with realistic demo data (local development / screenshots only).

    python manage.py seed_demo --username khattab

Refuses to run when the workshop already has work orders, so it can never mix
demo rows into real data. Team members it creates have unusable passwords.
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.models import PlateStyle
from apps.customers.models import BookingRequest, Customer, Vehicle
from apps.inventory.models import Part, move_stock
from apps.workorders.models import Bay, OrderTechnician, WorkOrder, WorkOrderItem

CUSTOMERS = [
    'ناصر الهاجري', 'سالم المري', 'محمد الكعبي', 'خالد النعيمي', 'يوسف العبدالله', 'عمر السويدي', 'حمد الكواري',
    'عبدالله المهندي', 'فهد الدوسري', 'جاسم السليطي', 'علي المناعي', 'أحمد الخليفي', 'راشد البوعينين', 'سعود العطية',
    'مبارك الشهواني', 'ماجد الأنصاري', 'طارق عبدالرحمن', 'مريم الهاجري', 'نورة المري', 'شركة الريان للمقاولات',
    'بدر الملا', 'حسن إبراهيم', 'وليد الجابر', 'سلطان الغانم',
]
CARS = [
    ('تويوتا', 'لاندكروزر', 'أبيض'), ('لكزس', 'LX600', 'أسود'), ('نيسان', 'باترول', 'فضي'), ('تويوتا', 'كامري', 'أبيض'),
    ('هيونداي', 'سوناتا', 'رمادي'), ('كيا', 'سبورتاج', 'أحمر'), ('جي إم سي', 'يوكن', 'أسود'), ('شيفروليه', 'تاهو', 'أبيض'),
    ('مرسيدس', 'C200', 'فضي'), ('بي إم دبليو', 'X5', 'أزرق'), ('ميتسوبيشي', 'باجيرو', 'أبيض'), ('فورد', 'إكسبلورر', 'رمادي'),
    ('تويوتا', 'هايلكس', 'أبيض'), ('نيسان', 'صني', 'فضي'), ('لاند روفر', 'رينج روفر', 'أسود'), ('هوندا', 'أكورد', 'أبيض'),
]
COMPLAINTS = [
    ('صوت طقطقة من الأمام عند المطبات', ['front_axle']), ('المكيف لا يبرّد جيداً', ['ac']),
    ('لمبة المحرك مضيئة واهتزاز عند التوقف', ['engine']), ('تسريب زيت تحت المحرك', ['engine']),
    ('الجير ينقل متأخراً ويضرب', ['transmission']), ('صرير عند الفرامل', ['front_axle', 'rear_axle']),
    ('البطارية تفرغ بسرعة', ['electrical']), ('صيانة دورية 10,000 كم', ['engine']), ('اهتزاز الدركسون على السرعات العالية', ['tires']),
    ('رائحة بنزين داخل السيارة', ['fuel']), ('صوت عالي من الشكمان', ['exhaust']), ('خدش وصدمة في الباب الخلفي', ['body']),
]
LABOR = [('فحص كمبيوتر شامل', 150), ('تغيير زيت وفلتر', 80), ('أجور تغيير فحمات', 120), ('أجور صيانة مكيف', 250),
         ('ترصيص وميزان', 100), ('أجور تغيير بواجي', 90), ('أجور فحص جير', 200), ('أجور سمكرة وصبغ', 650)]
PARTS = [('زيت محرك 5W-30 (لتر)', 'OIL-530', 22, 38), ('فلتر زيت تويوتا', 'F-TY-01', 18, 35), ('فحمات أمامية', 'BR-F-220', 140, 260),
         ('فحمات خلفية', 'BR-R-180', 110, 210), ('بواجي إريديوم', 'SP-IR-4', 35, 65), ('فلتر هواء', 'AF-120', 30, 60),
         ('فلتر مكيف', 'CF-090', 25, 55), ('غاز فريون R134a', 'GAS-134', 60, 140), ('بطارية 70 أمبير', 'BAT-70', 280, 420),
         ('سير مكينة', 'BELT-6PK', 75, 150), ('ماء رديتر (جالون)', 'COOL-1G', 20, 40), ('زيت جير ATF', 'ATF-4L', 95, 180),
         ('مساعد أمامي', 'SH-F-01', 320, 560), ('لمبة LED أمامية', 'LED-H11', 45, 90), ('مساحات زجاج', 'WIP-22', 25, 50)]


def _phone():
    return f'+974{random.choice("3567")}{random.randint(1000000, 9999999)}'


class Command(BaseCommand):
    help = 'Fill a workshop with realistic demo data (local only).'

    def add_arguments(self, parser):
        parser.add_argument('--username', required=True, help='an owner of the workshop to fill')
        parser.add_argument('--seed', type=int, default=7)

    @transaction.atomic
    def handle(self, username, seed, **_):
        random.seed(seed)
        owner = User.objects.filter(username=username).select_related('workshop').first()
        if not owner or not owner.workshop:
            raise CommandError(f'User "{username}" with a workshop was not found.')
        ws = owner.workshop
        if WorkOrder.objects.filter(workshop=ws).exists():
            raise CommandError(f'"{ws.name}" already has work orders; refusing to add demo data.')
        now = timezone.now()
        today = timezone.localdate()

        techs = []
        for uname, name in [('tech_majid', 'ماجد'), ('tech_anwar', 'أنور'), ('tech_ravi', 'رافي')]:
            u, _ = User.objects.get_or_create(username=f'{uname}_{ws.pk}', defaults={'first_name': name, 'workshop': ws, 'role': 'technician'})
            u.set_unusable_password(); u.save(); techs.append(u)
        adv, _ = User.objects.get_or_create(username=f'advisor_{ws.pk}', defaults={'first_name': 'سامي', 'workshop': ws, 'role': 'advisor'})
        adv.set_unusable_password(); adv.save()

        bays = [Bay.objects.get_or_create(workshop=ws, name=f'منصة {i}', defaults={'position': i})[0] for i in range(1, 7)]
        parts, target = [], {}
        for i, (pname, psku, pcost, pprice) in enumerate(PARTS):
            parts.append(Part.objects.create(workshop=ws, name=pname, sku=psku, cost=pcost, price=pprice, min_quantity=4))
            target[parts[-1].pk] = random.choice([1, 2, 3]) if i in (2, 8, 12) else random.randint(8, 40)   # what should be left on the shelf

        styles = {s.code: s for s in PlateStyle.objects.filter(is_active=True)}
        style_pool = ['private'] * 8 + ['taxi', 'limousine', 'export', 'commercial', 'police']
        vehicles = []
        for i, name in enumerate(CUSTOMERS):
            c = Customer.objects.create(workshop=ws, name=name, phone=_phone())
            for _ in range(2 if i % 5 == 0 else 1):
                make, model, color = random.choice(CARS)
                code = random.choice(style_pool)
                v = Vehicle.objects.create(
                    workshop=ws, customer=c, plate=str(random.randint(10000, 999999) if code == 'private' else random.randint(1000, 99999)),
                    plate_style=styles.get(code) or styles.get('private'), make=make, model=model, color=color,
                    year=random.randint(2015, 2025), next_service_km=random.choice([None, 60000, 85000]),
                    next_service_date=today + timedelta(days=random.randint(-5, 25)) if random.random() < .3 else None)
                vehicles.append(v)

        # orders over the last 30 days: most delivered and paid, the rest spread across today's floor
        live = (['received'] * 3 + ['quoted'] * 2 + ['approved'] * 2 + ['in_progress'] * 4 + ['ready'] * 3)
        plan = [('delivered', d) for d in sorted(random.choices(range(1, 31), k=34), reverse=True)] + [(s, 0) for s in live]
        random.shuffle(vehicles)
        bay_iter = iter(bays[:4])
        for n, (status, days_ago) in enumerate(plan):
            v = vehicles[n % len(vehicles)]
            text, zones = random.choice(COMPLAINTS)
            created = now - timedelta(days=days_ago, hours=random.randint(0, 6), minutes=random.randint(0, 59))
            o = WorkOrder.objects.create(workshop=ws, customer=v.customer, vehicle=v, status=status, complaint=text, zones=zones,
                                         odometer=random.randint(20000, 240000))
            OrderTechnician.objects.create(order=o, user=random.choice(techs))
            WorkOrder.objects.filter(pk=o.pk).update(created_at=created)
            for desc, price in random.sample(LABOR, random.randint(1, 2)):
                WorkOrderItem.objects.create(order=o, kind='labor', description=desc, quantity=1, unit_price=price)
            for p in random.sample(parts, random.randint(0, 3)):
                q = random.choice([1, 1, 2, 4]) if 'لتر' in p.name else 1
                WorkOrderItem.objects.create(order=o, kind='part', part=p, description=p.name, quantity=q, unit_price=p.price, unit_cost=p.cost)
            if status == 'in_progress':
                b = next(bay_iter, None)
                if b:
                    o.bay = b; o.started_at = now - timedelta(minutes=random.randint(20, 150)); o.estimated_minutes = random.choice([60, 90, 120, 180]); o.save()
            if status in ('delivered', 'ready'):
                inv = Invoice.objects.create(workshop=ws, order=o, issued_at=created + timedelta(hours=random.randint(2, 30)),
                                             discount=Decimal(random.choice([0, 0, 0, 20, 50])))
                if status == 'delivered':
                    Payment.objects.create(invoice=inv, amount=inv.total, method=random.choice(['cash', 'card', 'card', 'transfer']),
                                           paid_at=min(inv.issued_at + timedelta(hours=random.randint(0, 20)), now))
        # Stock: delivered orders took their parts off the shelf, so the opening quantity is what is left plus what they took
        # (the orders above were created already delivered, which bypasses the delivery step that normally deducts stock).
        delivered = list(WorkOrder.objects.filter(workshop=ws, status='delivered').order_by('created_at'))
        used = {}
        for o in delivered:
            for it in o.items.filter(part__isnull=False):
                used[it.part_id] = used.get(it.part_id, 0) + it.quantity
        for part in parts:
            move_stock(part, target[part.pk] + used.get(part.pk, 0), 'opening', unit_cost=part.cost)
        for o in delivered:
            for it in o.items.filter(part__isnull=False).select_related('part'):
                move_stock(it.part, -it.quantity, 'order', order=o)
            WorkOrder.objects.filter(pk=o.pk).update(stock_deducted=True)
        # a few payments today so the live tiles are not empty
        for inv in Invoice.objects.filter(workshop=ws, order__status='ready')[:2]:
            Payment.objects.create(invoice=inv, amount=(inv.total / 2).quantize(Decimal('1')), method='card', paid_at=now - timedelta(minutes=random.randint(10, 200)))

        for v in random.sample(vehicles, 3):
            BookingRequest.objects.create(workshop=ws, vehicle=v, preferred_date=today + timedelta(days=random.randint(1, 6)),
                                          note=random.choice(['صيانة دورية', 'فحص قبل السفر', 'تغيير زيت']))

        self.stdout.write(self.style.SUCCESS(
            f'{ws.name}: {Customer.objects.filter(workshop=ws).count()} customers, {len(vehicles)} vehicles, '
            f'{WorkOrder.objects.filter(workshop=ws).count()} orders, {Invoice.objects.filter(workshop=ws).count()} invoices, '
            f'{len(parts)} parts, 6 bays, 4 team members.'))
