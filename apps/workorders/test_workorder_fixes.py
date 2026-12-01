"""Owner's four work-order complaints (2026-12-01): pricing the AI suggestions, deleting several lines,
not registering a customer twice, and more than one technician on an order."""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.customers import matching
from apps.customers.models import Customer, Vehicle
from apps.inventory.models import Part
from apps.payroll.models import Employee
from apps.payroll.services import technician_earnings
from .models import Diagnosis, OrderTechnician, WorkOrder, WorkOrderItem
from .tests import make_shop


class Base(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.c.name, self.c.phone = 'خطاب أحمد', '55123456'
        self.c.save()
        self.client.login(username='u_A', password='pass123')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x')

    def post(self, url_name, /, *args, **data):
        return self.client.post(reverse(url_name, args=args), data)

    def line(self, price=100, **kw):
        return WorkOrderItem.objects.create(order=self.o, description=kw.pop('description', 'Job'), unit_price=price, **kw)


class SuggestionTests(Base):
    def setUp(self):
        super().setUp()
        self.d = Diagnosis.objects.create(order=self.o, result={
            'severity': 'caution', 'summary': 's', 'severity_reason': 'r', 'causes': [], 'follow_up_questions': [],
            'suggested_items': [{'kind': 'labor', 'description': 'فحص الكهرباء', 'quantity': 1},
                                {'kind': 'part', 'description': 'بطارية', 'quantity': 1}]})

    def apply(self, **data):
        return self.post('orders:apply_suggestions', self.o.pk, self.d.pk, **data)

    def test_nothing_is_added_while_a_ticked_line_has_no_price(self):
        for blank in ('', '   ', 'abc', '-1'):
            self.apply(pick=['0', '1'], price_0='50', price_1=blank)
            self.assertEqual(self.o.items.count(), 0, repr(blank))

    def test_a_line_is_never_added_twice(self):
        self.apply(pick=['0', '0'], price_0='50')
        self.apply(pick=['0'], price_0='50')
        self.assertEqual(self.o.items.count(), 1)
        self.line(description='بطاريه', price=10)        # typed by hand, other spelling of the same words
        self.apply(pick=['1'], price_1='300')
        self.assertEqual(self.o.items.count(), 2)

    def test_stock_part_is_linked_and_its_price_offered(self):
        part = Part.objects.create(workshop=self.ws, name='بطارية', price=320, cost=200)
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertContains(page, 'value="320')
        self.apply(pick=['1'], price_1='320')
        item = self.o.items.get()
        self.assertEqual((item.part, item.unit_cost, item.kind), (part, Decimal('200'), 'part'))

    def test_bad_index_is_ignored(self):
        self.apply(pick=['-1', '9', 'x'], price_9='5')
        self.assertEqual(self.o.items.count(), 0)

    def test_result_opens_in_a_window_only_when_asked(self):
        url = reverse('orders:detail', args=[self.o.pk])
        self.assertContains(self.client.get(url), 'id="diagdlg"')
        self.assertNotContains(self.client.get(url), 'data-open-now')
        self.assertContains(self.client.get(url + '?diag=1'), 'data-open-now')


class BulkDeleteTests(Base):
    def test_only_the_ticked_lines_go(self):
        a, b, c = self.line(), self.line(), self.line()
        self.post('orders:items_delete', self.o.pk, item=[a.pk, c.pk, 'x'])
        self.assertEqual(list(self.o.items.all()), [b])

    def test_approved_order_loses_only_pending_extras(self):
        a, b = self.line(), self.line(approval='pending')
        WorkOrder.objects.filter(pk=self.o.pk).update(status='approved')
        self.post('orders:items_delete', self.o.pk, item=[a.pk, b.pk])
        self.assertEqual(list(self.o.items.all()), [a])

    def test_lines_of_another_order_stay_and_a_technician_is_refused(self):
        other = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='y')
        keep = WorkOrderItem.objects.create(order=other, description='k', unit_price=1)
        self.post('orders:items_delete', self.o.pk, item=[keep.pk])
        self.assertTrue(WorkOrderItem.objects.filter(pk=keep.pk).exists())
        User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.post('orders:items_delete', self.o.pk, item=[keep.pk]).status_code, 403)


class DuplicateCustomerTests(Base):
    def quick(self, **data):
        base = {'plate': '999111', 'complaint': 'noise', 'make': 'Toyota', 'customer_name': 'خطاب احمد',
                'customer_phone': '55123456'}
        return self.post('orders:quick', **dict(base, **data))

    def count(self):
        return Customer.objects.filter(workshop=self.ws).count()

    def new_car(self):
        return Vehicle.objects.get(workshop=self.ws, plate='999111')

    def test_chosen_customer_gets_the_second_car(self):
        n = self.count()
        self.quick(customer_id=self.c.pk)
        self.assertEqual((self.count(), self.new_car().customer), (n, self.c))

    def test_same_phone_written_another_way_is_the_same_person(self):
        n = self.count()
        self.quick(customer_phone='+974 5512 3456')
        self.assertEqual((self.count(), self.new_car().customer), (n, self.c))

    def test_same_qid_is_the_same_person_and_a_missing_qid_is_filled_in(self):
        self.quick(customer_qid='28463400001')
        self.c.refresh_from_db()
        self.assertEqual(self.c.qid, '28463400001')
        n = self.count()
        self.quick(plate='999222', customer_phone='66000000', customer_qid='28463400001')
        self.assertEqual((self.count(), Vehicle.objects.get(plate='999222').customer), (n, self.c))

    def test_qid_of_one_person_with_phone_of_another_is_refused(self):
        Customer.objects.create(workshop=self.ws, name='B', phone='66000000', qid='28463400002')
        self.quick(customer_qid='28463400002')
        self.assertFalse(Vehicle.objects.filter(plate='999111').exists())

    def test_same_name_needs_a_choice_or_a_confirmation(self):
        n = self.count()
        r = self.quick(customer_phone='66000000')
        self.assertContains(r, 'name="new_customer"')
        self.assertEqual((self.count(), WorkOrder.objects.filter(workshop=self.ws).count()), (n, 1))
        self.quick(customer_phone='66000000', new_customer='1')
        self.assertEqual(self.count(), n + 1)

    def test_bad_qid_and_foreign_customer_id_are_refused(self):
        other = make_shop('B')[2]
        for data in ({'customer_qid': '12ab'}, {'customer_id': other.pk}):
            self.quick(**data)
            self.assertFalse(Vehicle.objects.filter(workshop=self.ws, plate='999111').exists(), data)

    def test_suggestions_by_name_phone_and_qid_stay_inside_the_workshop(self):
        self.c.qid = '28463400001'
        self.c.save()
        make_shop('B')
        for q in ('خطاب', 'احمد', '5512', '+974 55123456', '2846340'):
            found = self.client.get(reverse('customers:suggest'), {'q': q}).json()['results']
            self.assertEqual([r['id'] for r in found], [self.c.pk], q)
            self.assertTrue(found[0]['vehicles'])
        self.assertEqual(self.client.get(reverse('customers:suggest'), {'q': 'خ'}).json()['results'], [])
        User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.client.get(reverse('customers:suggest'), {'q': 'خطاب'}).status_code, 403)

    def test_new_customer_page_stops_duplicates(self):
        n = self.count()
        self.post('customers:create', name='خطاب احمد', phone='66000000', language='ar')
        self.post('customers:create', name='Someone', phone='0097455123456', language='ar')
        self.assertEqual(self.count(), n)
        self.post('customers:create', name='خطاب احمد', phone='66000000', language='ar', confirm_new='on')
        self.assertEqual(self.count(), n + 1)

    def test_phone_matching(self):
        self.assertTrue(matching.same_phone('0501234567', '+966 50 123 4567'))
        self.assertTrue(matching.same_phone('٥٥١٢٣٤٥٦', '55123456'))
        self.assertFalse(matching.same_phone('55123456', '55123457'))
        self.assertFalse(matching.same_phone('3456', '55123456'))


class TeamTests(Base):
    def setUp(self):
        super().setUp()
        self.elec, self.mech = (User.objects.create_user(n, password='pass123', workshop=self.ws, role='technician')
                                for n in ('elec', 'mech'))

    def add(self, user, task=''):
        self.post('orders:assign', self.o.pk, technician=user.pk, task=task)

    def test_two_technicians_each_with_a_part_both_see_the_order(self):
        self.add(self.elec, 'كهرباء')
        self.add(self.mech, 'ميكانيكا')
        self.assertEqual(list(self.o.assignments.values_list('user__username', 'task')), [('elec', 'كهرباء'), ('mech', 'ميكانيكا')])
        for name in ('elec', 'mech'):
            self.client.login(username=name, password='pass123')
            self.assertEqual(self.client.get(reverse('orders:detail', args=[self.o.pk])).status_code, 200)
            self.assertContains(self.client.get(reverse('orders:mine')), reverse('orders:detail', args=[self.o.pk]))

    def test_the_car_is_ready_only_when_every_technician_has_finished(self):
        self.add(self.elec)
        self.add(self.mech)
        WorkOrder.objects.filter(pk=self.o.pk).update(status='in_progress')
        for name, expected in (('elec', 'in_progress'), ('mech', 'ready')):
            self.client.login(username=name, password='pass123')
            self.post('orders:set_status', self.o.pk, status='ready')
            self.o.refresh_from_db()
            self.assertEqual(self.o.status, expected, name)
        self.client.login(username='u_A', password='pass123')
        self.post('orders:set_status', self.o.pk, status='in_progress')     # reopened: both parts are open again
        self.assertFalse(self.o.assignments.filter(done_at__isnull=False).exists())

    def test_labour_is_split_by_line_and_the_shared_rest_equally(self):
        self.add(self.elec)
        self.add(self.mech)
        mine = self.line(price=Decimal('300'), kind='labor')
        self.line(price=Decimal('100.01'), kind='labor')
        self.line(price=Decimal('500'), kind='part')
        self.post('orders:item_technician', self.o.pk, mine.pk, technician=self.elec.pk)
        self.assertEqual(self.o.labor_shares(), {self.elec.pk: Decimal('350.01'), self.mech.pk: Decimal('50.00')})
        WorkOrder.objects.filter(pk=self.o.pk).update(status='delivered')
        inv = Invoice.objects.create(workshop=self.ws, order=self.o, discount=0)
        Payment.objects.create(invoice=inv, amount=inv.total, method='cash')
        paid = []
        for n, user in enumerate((self.elec, self.mech), 1):
            emp = Employee.objects.create(workshop=self.ws, name=user.username, user=user)
            from django.utils import timezone
            total, orders = technician_earnings(emp, timezone.localdate(), timezone.localdate())
            self.assertEqual(len(orders), 1)
            paid.append(total)
        self.assertEqual((paid, sum(paid)), ([Decimal('350.01'), Decimal('50.00')], Decimal('400.01')))

    def test_removing_a_technician_makes_their_lines_shared(self):
        self.add(self.elec)
        self.add(self.mech)
        item = self.line(kind='labor')
        self.post('orders:item_technician', self.o.pk, item.pk, technician=self.elec.pk)
        self.post('orders:unassign', self.o.pk, self.elec.pk)
        item.refresh_from_db()
        self.assertIsNone(item.technician)
        self.assertEqual(self.o.labor_shares(), {self.mech.pk: Decimal('100.00')})

    def test_a_line_takes_only_a_technician_of_this_order_and_not_after_delivery(self):
        self.add(self.elec)
        item = self.line(kind='labor')
        self.post('orders:item_technician', self.o.pk, item.pk, technician=self.mech.pk)
        item.refresh_from_db()
        self.assertIsNone(item.technician)
        WorkOrder.objects.filter(pk=self.o.pk).update(status='delivered')
        self.post('orders:item_technician', self.o.pk, item.pk, technician=self.elec.pk)
        self.post('orders:unassign', self.o.pk, self.elec.pk)
        item.refresh_from_db()
        self.assertEqual((item.technician, self.o.assignments.count()), (None, 1))

    def test_new_order_form_takes_several_technicians(self):
        self.post('orders:create', vehicle=self.v.pk, complaint='z', technicians=[self.elec.pk, self.mech.pk])
        self.assertEqual(OrderTechnician.objects.filter(order__complaint='z').count(), 2)

    def test_pages_render_for_a_team(self):
        self.add(self.elec, 'كهرباء')
        self.add(self.mech)
        self.line(kind='labor')
        self.line(kind='labor')
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertContains(page, 'id="bulkdel"')
        self.assertContains(page, 'data-autosubmit-select')
        for name in ('orders:bays', 'orders:create', 'payroll:technicians', 'reports:overview'):
            try:
                url = reverse(name)
            except Exception:
                continue
            self.assertEqual(self.client.get(url).status_code, 200, name)
        self.assertEqual(self.client.get(reverse('customers:vehicle_detail', args=[self.v.pk])).status_code, 200)
