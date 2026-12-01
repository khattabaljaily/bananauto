from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.test_ops import order, shop
from apps.finance.models import Entry
from apps.finance.services import default_cashbox
from apps.workorders.models import WorkOrderItem

from . import services
from .models import Advance, Employee, Incentive, Payslip
from .services import PayrollError
from apps.workorders.models import OrderTechnician

D = Decimal
D1, D30 = date(2026, 10, 1), date(2026, 10, 31)   # a finished month: nothing is dated in the future


def team(order):
    return list(order.assignments.values_list('user_id', flat=True))


def balance(emp):
    return Entry.objects.filter(employee=emp).aggregate(s=Sum('employee_amount'))['s'] or D('0')


class PayCase(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.box = default_cashbox(self.ws.pk, 'cash')
        self.emp = Employee.objects.create(workshop=self.ws, name='Majid', job_title='Mechanic', pay_type='monthly', rate=3000)
        self.client.login(username='o_A', password='pass123')

    def advance(self, amount=500, when=D1):
        return services.create_advance(self.ws, self.owner, self.emp, amount, when, self.box, 'rent')

    def bonus(self, amount=200, **kw):
        return services.create_incentive(self.ws, self.owner, self.emp, 'bonus', amount, 'good work', D30, **kw)

    def deduction(self, amount=100):
        return services.create_incentive(self.ws, self.owner, self.emp, 'deduction', amount, 'late', D30)

    def slip(self, base=3000, **kw):
        return services.create_payslip(self.ws, self.owner, self.emp, D1, D30, base, self.box, **kw)


class AdvanceTests(PayCase):
    def test_advance_leaves_the_box_and_the_employee_owes_it(self):
        self.advance(500)
        self.assertEqual((self.box.balance, balance(self.emp)), (-500, -500))
        e = Entry.objects.get(kind='advance')
        self.assertEqual((e.cash, e.employee_amount, e.cashbox_id), (-500, -500, self.box.pk))

    def test_cancelling_an_advance_reverses_it_and_keeps_the_trail(self):
        a = self.advance(500)
        services.cancel_advance(a)
        self.assertEqual((self.box.balance, balance(self.emp)), (0, 0))
        self.assertEqual(Entry.objects.filter(kind='advance').count(), 2)

    def test_a_deducted_advance_cannot_be_cancelled(self):
        a = self.advance(500)
        services.pay_payslip(self.slip(advance_ids=[a.pk]))
        with self.assertRaises(PayrollError):
            services.cancel_advance(Advance.objects.get())

    def test_non_positive_amount_refused(self):
        for bad in ('0', '-5', 'abc'):
            with self.assertRaises(PayrollError):
                self.advance(bad)


class IncentiveTests(PayCase):
    def test_bonus_with_salary_is_owed_not_paid(self):
        self.bonus(200)
        self.assertEqual((balance(self.emp), self.box.balance), (200, 0))

    def test_immediate_bonus_is_paid_from_the_box_and_nets_to_zero(self):
        self.bonus(200, payout='immediate', cashbox=self.box)
        self.assertEqual((balance(self.emp), self.box.balance), (0, -200))
        self.assertEqual(Entry.objects.filter(employee=self.emp).count(), 2)   # the bonus and its payment both show
        self.assertEqual(Incentive.objects.get().status, 'paid')

    def test_immediate_needs_a_box_and_a_deduction_is_always_with_salary(self):
        with self.assertRaises(PayrollError):
            self.bonus(50, payout='immediate')
        d = services.create_incentive(self.ws, self.owner, self.emp, 'deduction', 50, 'x', D30, payout='immediate', cashbox=self.box)
        self.assertEqual((d.payout, d.cashbox_id, balance(self.emp)), ('with_salary', None, -50))

    def test_cancel_reverses_pending_and_immediate_but_not_used_ones(self):
        b = self.bonus(200)
        services.cancel_incentive(b)
        self.assertEqual(balance(self.emp), 0)
        i = self.bonus(100, payout='immediate', cashbox=self.box)
        services.cancel_incentive(i)
        self.assertEqual((balance(self.emp), self.box.balance), (0, 0))
        used = self.bonus(70)
        services.pay_payslip(self.slip(incentive_ids=[used.pk]))
        with self.assertRaises(PayrollError):
            services.cancel_incentive(Incentive.objects.get(pk=used.pk))


class PayslipTests(PayCase):
    def test_full_cycle_leaves_a_zero_balance_and_the_right_cash_out(self):
        self.advance(500)
        b, d = self.bonus(200), self.deduction(100)
        s = self.slip(3000, advance_ids=[Advance.objects.get().pk], incentive_ids=[b.pk, d.pk])
        self.assertEqual((s.bonus, s.deductions, s.advances_deducted, s.net), (200, 100, 500, 2600))
        self.assertEqual(Entry.objects.filter(kind='salary').count(), 0)   # a draft books nothing
        services.pay_payslip(s)
        s.refresh_from_db()
        self.assertEqual((s.status, s.paid_at), ('paid', timezone.localdate()))
        self.assertEqual(self.box.balance, -500 - 2600)   # the advance earlier, the net now
        self.assertEqual(balance(self.emp), 0)
        self.assertEqual((Advance.objects.get().status, set(Incentive.objects.values_list('status', flat=True))), ('deducted', {'paid'}))

    def test_a_slip_paid_before_its_period_ends_is_booked_on_the_payday(self):
        t = timezone.localdate()
        s = services.create_payslip(self.ws, self.owner, self.emp, t.replace(day=1), t + timedelta(days=10), 1000, self.box)
        services.pay_payslip(s)
        self.assertEqual(Entry.objects.get(kind='salary').date, t)

    def test_salary_and_payment_entries_carry_the_period(self):
        services.pay_payslip(self.slip(3000))
        sal = Entry.objects.get(kind='salary')
        pay = Entry.objects.get(kind='staff_payment')
        self.assertEqual((sal.date, sal.employee_amount, pay.cash, pay.extra), (D30, 3000, -3000, 'salary'))
        self.assertIn('2026-10-01', sal.title())

    def test_cancelling_a_paid_slip_reverses_and_frees_advances_and_bonuses(self):
        self.advance(500)
        b = self.bonus(200)
        s = self.slip(3000, advance_ids=[Advance.objects.get().pk], incentive_ids=[b.pk])
        services.pay_payslip(s)
        services.cancel_payslip(s)
        self.assertEqual(Payslip.objects.get().status, 'cancelled')
        self.assertEqual((Advance.objects.get().status, Advance.objects.get().payslip_id), ('pending', None))
        self.assertEqual((Incentive.objects.get().status, Incentive.objects.get().payslip_id), ('pending', None))
        self.assertEqual((self.box.balance, balance(self.emp)), (-500, -500 + 200))   # only the advance and the bonus remain
        self.assertEqual(Entry.objects.filter(kind='salary').count(), 2)   # original + reversal stay visible
        services.pay_payslip(self.slip(3000, advance_ids=[Advance.objects.get().pk], incentive_ids=[b.pk]))   # free to use again
        self.assertEqual(balance(self.emp), 0)

    def test_net_cannot_be_negative(self):
        self.advance(5000)
        with self.assertRaises(PayrollError):
            self.slip(3000, advance_ids=[Advance.objects.get().pk])

    def test_items_cannot_sit_on_two_drafts_or_belong_to_someone_else(self):
        a = self.advance(100)
        self.slip(3000, advance_ids=[a.pk])
        with self.assertRaises(PayrollError):
            self.slip(3000, advance_ids=[a.pk])
        other = Employee.objects.create(workshop=self.ws, name='Other', rate=1)
        b = Advance.objects.create(workshop=self.ws, employee=other, amount=5, date=D1, cashbox=self.box)
        with self.assertRaises(PayrollError):
            self.slip(3000, advance_ids=[b.pk])

    def test_pay_rereads_what_is_still_pending(self):
        a, b = self.advance(500), self.bonus(200)
        s = self.slip(3000, advance_ids=[a.pk], incentive_ids=[b.pk])
        Advance.objects.filter(pk=a.pk).update(status='cancelled')   # cancelled after the draft was made
        services.pay_payslip(s)
        s.refresh_from_db()
        self.assertEqual((s.advances_deducted, s.net), (0, 3200))

    def test_only_drafts_are_paid_or_deleted_and_only_paid_ones_cancelled(self):
        s = self.slip()
        with self.assertRaises(PayrollError):
            services.cancel_payslip(s)
        services.pay_payslip(s)
        for fn in (services.pay_payslip, services.delete_draft):
            with self.assertRaises(PayrollError):
                fn(s)

    def test_deleting_a_draft_releases_its_items(self):
        a = self.advance(100)
        s = self.slip(3000, advance_ids=[a.pk])
        services.delete_draft(s)
        self.assertEqual((Payslip.objects.count(), Advance.objects.get().payslip_id), (0, None))

    def test_daily_pay_slip_keeps_units_and_zero_net_pays_nothing(self):
        e = Employee.objects.create(workshop=self.ws, name='Day', pay_type='daily', rate=80)
        s = services.create_payslip(self.ws, self.owner, e, D1, D30, 80 * 20, self.box, units=20)
        self.assertEqual((s.units, s.base_amount), (20, 1600))
        z = Employee.objects.create(workshop=self.ws, name='Zero', rate=0)
        services.pay_payslip(services.create_payslip(self.ws, self.owner, z, D1, D30, 0, self.box))
        self.assertFalse(Entry.objects.filter(employee=z).exists())


class TechnicianTests(PayCase):
    def setUp(self):
        super().setUp()
        self.tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.emp.user = self.tech
        self.emp.save()

    def invoice(self, labor=300, part=200, discount=0, paid=True, tech=None, days_ago=0):
        o = order(self.ws, self.c, self.v, status='delivered')
        OrderTechnician.objects.create(order=o, user=tech or self.tech)
        WorkOrderItem.objects.create(order=o, kind='labor', description='Job', quantity=1, unit_price=labor)
        WorkOrderItem.objects.create(order=o, kind='part', description='Part', quantity=1, unit_price=part)
        inv = Invoice.objects.create(workshop=self.ws, order=o, discount=discount)
        if paid:
            Payment.objects.create(invoice=inv, amount=inv.total, method='cash', paid_at=timezone.now() - timedelta(days=days_ago))
        return inv

    def test_only_fully_paid_invoices_in_the_period_count_labour_only(self):
        self.invoice(300, 200)                       # 500 paid: labour 300
        self.invoice(100, 100, paid=False)           # not paid: nothing
        half = self.invoice(100, 100, paid=False)
        Payment.objects.create(invoice=half, amount=50, method='cash')   # partly paid: nothing
        t = timezone.localdate()
        total, orders = services.technician_earnings(self.emp, t - timedelta(days=1), t)
        self.assertEqual((total, len(orders)), (300, 1))

    def test_discount_is_shared_in_proportion_and_other_techs_and_periods_are_left_out(self):
        self.invoice(300, 200, discount=50)          # 450 paid; labour 300 * 450/500 = 270
        other = User.objects.create_user('t2', password='pass123', workshop=self.ws, role='technician')
        self.invoice(900, 0, tech=other)
        self.invoice(400, 0, days_ago=40)            # paid long before the period
        t = timezone.localdate()
        total, _o = services.technician_earnings(self.emp, t - timedelta(days=2), t)
        self.assertEqual(total, 270)

    def test_commission_becomes_a_bonus_on_the_slip(self):
        self.invoice(300, 200)
        t = timezone.localdate()
        s = services.create_payslip(self.ws, self.owner, self.emp, t - timedelta(days=1), t, 1000, self.box, commission_pct='10')
        self.assertEqual((s.bonus, s.net), (30, 1030))
        self.assertIn('10%', Incentive.objects.get().description)
        services.pay_payslip(s)
        self.assertEqual(balance(self.emp), 0)

    def test_no_login_means_no_earnings(self):
        e = Employee.objects.create(workshop=self.ws, name='Worker', rate=1)
        self.assertEqual(services.technician_earnings(e, D1, D30), (0, []))


class ReportTests(PayCase):
    def test_staff_cost_enters_the_month_report_and_net_profit(self):
        t = timezone.localdate()
        self.advance(500, when=t)
        services.create_incentive(self.ws, self.owner, self.emp, 'bonus', 200, 'good', t)
        s = services.create_payslip(self.ws, self.owner, self.emp, t.replace(day=1), t, 3000, self.box,
                                    incentive_ids=[Incentive.objects.get().pk])
        services.pay_payslip(s)
        r = self.client.get(reverse('reports:overview'))
        self.assertEqual(r.context['payroll'], 3000 + 200)
        self.assertEqual(r.context['net'], -3200)
        rep = self.client.get(reverse('payroll:report'))
        self.assertEqual(rep.context['total'], 3200)
        self.assertEqual(rep.context['months'][0]['cost'], 3200)

    def test_deductions_lower_the_cost(self):
        services.create_incentive(self.ws, self.owner, self.emp, 'deduction', 100, 'late', timezone.localdate())
        self.assertEqual(self.client.get(reverse('reports:overview')).context['payroll'], -100)


class TechnicianPageTests(PayCase):
    def test_monthly_performance_per_technician(self):
        tech = User.objects.create_user('tech', first_name='Ali', password='pass123', workshop=self.ws, role='technician')
        idle = User.objects.create_user('idle', password='pass123', workshop=self.ws, role='technician')
        t = timezone.now()
        for hours, stars in ((1, 5), (3, 3)):
            o = order(self.ws, self.c, self.v, status='delivered', estimated_minutes=120)
            OrderTechnician.objects.create(order=o, user=tech)
            WorkOrderItem.objects.create(order=o, kind='labor', description='Job', quantity=1, unit_price=200)
            WorkOrderItem.objects.create(order=o, kind='part', description='Part', quantity=1, unit_price=999)
            type(o).objects.filter(pk=o.pk).update(started_at=t - timedelta(hours=hours), ready_at=t, delivered_at=t)
            from apps.workorders.models import ServiceRating
            ServiceRating.objects.create(workshop=self.ws, order=o, stars=stars)
        r = self.client.get(reverse('payroll:technicians'))
        rows = {row['u'].username: row for row in r.context['rows']}
        a = rows['tech']
        self.assertEqual((a['orders'], a['labor'], a['avg'], a['over'], a['est'], a['stars'], a['rated']), (2, 400, 120, 1, 2, 4.0, 2))
        self.assertEqual((rows['idle']['orders'], rows['idle']['avg'], rows['idle']['stars']), (0, None, None))
        self.assertEqual(r.context['rows'][0]['u'], tech)   # best billing first

    def test_money_screens_sit_in_the_finance_group_and_people_screens_in_the_staff_group(self):
        import re
        html = self.client.get('/').content.decode()
        groups = {g: body for g, body in re.findall(r'data-group="(\w+)">(.*?)</div></div>', html, re.S)}
        for name in ('payslips', 'advances', 'incentives', 'report'):
            self.assertIn(reverse(f'payroll:{name}'), groups['money'], name)
            self.assertNotIn(reverse(f'payroll:{name}'), groups['hr'], name)
        for name in ('home', 'technicians'):
            self.assertIn(reverse(f'payroll:{name}'), groups['hr'], name)


class PagesAndAccessTests(PayCase):
    def test_pages_render_and_the_statement_shows_every_step_including_reversals(self):
        a = self.advance(500)
        b = self.bonus(200)
        s = self.slip(3000, advance_ids=[a.pk], incentive_ids=[b.pk])
        services.pay_payslip(s)
        services.cancel_payslip(s)
        for name, args in (('payroll:home', []), ('payroll:advances', []), ('payroll:incentives', []), ('payroll:payslips', []),
                           ('payroll:payslip_new', []), ('payroll:payslip', [s.pk]), ('payroll:report', []),
                           ('payroll:employee_new', []), ('payroll:employee_edit', [self.emp.pk]), ('payroll:technicians', [])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        r = self.client.get(reverse('finance:employee', args=[self.emp.pk]), {'from': '2026-01-01'})
        self.assertEqual(r.status_code, 200)
        kinds = [(row['e'].kind, row['e'].is_reversal) for row in r.context['rows']]
        self.assertIn(('salary', True), kinds)
        self.assertIn(('staff_payment', True), kinds)
        self.assertEqual(r.context['closing'], -500 + 200)

    def test_workflow_through_the_views(self):
        self.box.opening_balance = 10000
        self.box.save()
        p = {'employee': self.emp.pk, 'amount': '400', 'cashbox': self.box.pk, 'date': '2026-10-02', 'note': 'x'}
        self.client.post(reverse('payroll:advances'), p)
        adv = Advance.objects.get()
        self.client.post(reverse('payroll:incentives'), {'employee': self.emp.pk, 'kind': 'bonus', 'amount': '100', 'description': 'good',
                                                         'date': '2026-10-03', 'payout': 'with_salary'})
        inc = Incentive.objects.get()
        r = self.client.post(reverse('payroll:payslip_new'), {'employee': self.emp.pk, 'from': '2026-10-01', 'to': '2026-10-31',
                                                              'base': '3000', 'cashbox': self.box.pk, 'advance': [adv.pk], 'incentive': [inc.pk]})
        slip = Payslip.objects.get()
        self.assertRedirects(r, reverse('payroll:payslip', args=[slip.pk]))
        self.client.post(reverse('payroll:payslip_pay', args=[slip.pk]))
        slip.refresh_from_db()
        self.assertEqual((slip.status, slip.net, balance(self.emp)), ('paid', 2700, 0))
        self.client.post(reverse('payroll:payslip_cancel', args=[slip.pk]))
        slip.refresh_from_db()
        self.assertEqual(slip.status, 'cancelled')

    def test_staff_pages_are_owner_only_and_workshop_isolated(self):
        User.objects.create_user('adv', password='pass123', workshop=self.ws, role='advisor')
        ws2, o2, _c, _v = shop('B')
        other = Employee.objects.create(workshop=ws2, name='Secret', rate=1)
        self.assertEqual(self.client.get(reverse('payroll:employee_edit', args=[other.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('finance:employee', args=[other.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('payroll:home')), 'Secret')
        self.client.login(username='adv', password='pass123')
        for name in ('payroll:home', 'payroll:advances', 'payroll:payslips', 'payroll:report', 'payroll:technicians'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_cash_flow_page_counts_advances_and_staff_payments(self):
        self.advance(500, when=timezone.localdate())
        services.pay_payslip(services.create_payslip(self.ws, self.owner, self.emp, D1, timezone.localdate(), 3000, self.box))
        r = self.client.get(reverse('finance:home'))
        self.assertEqual(r.context['total_out'], 3500)

    def test_one_sign_in_account_has_one_employee_file(self):
        t = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.emp.user = t
        self.emp.save()
        self.assertEqual(self.client.get(reverse('payroll:technician_new') + f'?account={t.pk}').status_code, 404)


class EmployeeWithLoginTests(TestCase):
    def setUp(self):
        from apps.workorders.tests import make_shop
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        self.url = reverse('payroll:employee_new')
        self.base = {'name': 'سعيد', 'pay_type': 'monthly', 'rate': '3000', 'is_active': 'on', 'job_title': 'فني ميكانيكا'}

    def test_technician_account_created_with_the_file(self):
        r = self.client.post(reverse('payroll:technician_new'), dict(self.base, username='saeed', password='Strong-pass-77'))
        self.assertRedirects(r, reverse('payroll:technicians'))
        e = Employee.objects.get(name='سعيد')
        self.assertEqual((e.user.username, e.user.role, e.user.workshop), ('saeed', 'technician', self.ws))
        self.assertTrue(e.user.check_password('Strong-pass-77'))
        self.client.logout()
        self.assertTrue(self.client.login(username='saeed', password='Strong-pass-77'))
        self.assertEqual(self.client.get(reverse('orders:mine')).status_code, 200)
        self.assertEqual(self.client.get(reverse('payroll:home')).status_code, 403)       # a technician never opens staff pay

    def test_validation_and_no_login_file(self):
        r = self.client.post(reverse('payroll:technician_new'), dict(self.base, username='', password=''))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Employee.objects.count(), 0)
        r = self.client.post(self.url, dict(self.base, access='advisor', username='u_A', password='Strong-pass-77'))   # taken name
        self.assertEqual(Employee.objects.count(), 0)
        r = self.client.post(self.url, dict(self.base, access='none'))
        e = Employee.objects.get()
        self.assertIsNone(e.user)

    def test_edit_changes_password_but_not_username_or_role(self):
        self.client.post(self.url, dict(self.base, access='advisor', username='desk', password='Strong-pass-77'))
        e = Employee.objects.get()
        self.client.post(reverse('payroll:employee_edit', args=[e.pk]),
                         dict(self.base, access='technician', username='hacked', password='Other-pass-88'))
        e.refresh_from_db()
        self.assertEqual((e.user.username, e.user.role), ('desk', 'advisor'))
        self.assertTrue(e.user.check_password('Other-pass-88'))

    def test_each_page_keeps_to_its_own_people(self):
        self.client.post(self.url, dict(self.base, name='مكتب', access='advisor', username='desk', password='Strong-pass-77'))
        self.client.post(reverse('payroll:technician_new'), dict(self.base, name='ورشة', username='saeed', password='Strong-pass-77'))
        office, tech = Employee.objects.get(name='مكتب'), Employee.objects.get(name='ورشة')
        self.assertEqual([r[0] for r in self.client.get(reverse('payroll:home')).context['rows']], [office])
        self.assertEqual([r['file'] for r in self.client.get(reverse('payroll:technicians')).context['rows']], [tech.pk])
        self.assertEqual(self.client.get(reverse('payroll:employee_edit', args=[tech.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('payroll:technician_edit', args=[office.pk])).status_code, 404)
        page = self.client.get(reverse('payroll:technician_new'))
        self.assertNotContains(page, 'name="access"')
        self.assertEqual([v for v, _l in self.client.get(self.url).context['form'].fields['access'].choices], ['none', 'advisor', 'admin'])
        r = self.client.post(reverse('payroll:account_toggle', args=[tech.user.pk]))
        self.assertRedirects(r, reverse('payroll:technician_edit', args=[tech.pk]))

    def test_deleting_an_account_frees_the_username_and_keeps_history(self):
        from apps.workorders.models import WorkOrder
        self.client.post(self.url, dict(self.base, name='مكتب', access='advisor', username='desk', password='Strong-pass-77'))
        self.client.post(reverse('payroll:technician_new'), dict(self.base, name='ورشة', username='saeed', password='Strong-pass-77'))
        office, tech = Employee.objects.get(name='مكتب'), Employee.objects.get(name='ورشة')
        desk, saeed = office.user, tech.user
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x', status='delivered')
        OrderTechnician.objects.create(order=o, user=saeed)
        self.assertEqual(self.client.get(reverse('payroll:account_delete', args=[desk.pk])).status_code, 405)
        self.assertRedirects(self.client.post(reverse('payroll:account_delete', args=[desk.pk])),
                             reverse('payroll:employee_edit', args=[office.pk]))
        self.assertRedirects(self.client.post(reverse('payroll:account_delete', args=[saeed.pk])), reverse('payroll:technicians'))
        office.refresh_from_db(); tech.refresh_from_db(); o.refresh_from_db()
        self.assertIsNone(office.user)
        self.assertIsNotNone(tech.deleted_at)
        self.assertEqual((team(o), o.technician_names), ([saeed.pk], 'ورشة'))
        self.assertEqual(self.client.get(reverse('payroll:technicians')).context['rows'], [])
        page = self.client.get(reverse('payroll:home'))
        self.assertEqual([r[0] for r in page.context['rows']], [office])
        self.assertEqual(list(page.context['no_file']), [])
        for pk in (desk.pk, saeed.pk, self.owner.pk):   # already deleted, or an owner
            self.assertEqual(self.client.post(reverse('payroll:account_delete', args=[pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('payroll:account_toggle', args=[saeed.pk])).status_code, 404)
        self.client.post(reverse('payroll:technician_new'), dict(self.base, name='جديد', username='saeed', password='Strong-pass-77'))
        self.assertTrue(User.objects.filter(username='saeed', is_active=True).exists())
        self.client.logout()
        self.assertFalse(self.client.login(username='desk', password='Strong-pass-77'))

    def test_deleting_a_person_removes_them_from_every_list(self):
        self.client.post(self.url, dict(self.base, name='مكتب', access='advisor', username='desk', password='Strong-pass-77'))
        self.client.post(self.url, dict(self.base, name='بلا حساب', access='none'))
        self.client.post(reverse('payroll:technician_new'), dict(self.base, name='ورشة', username='saeed', password='Strong-pass-77'))
        for name, back in (('مكتب', 'payroll:home'), ('بلا حساب', 'payroll:home'), ('ورشة', 'payroll:technicians')):
            e = Employee.objects.get(name=name)
            edit = 'payroll:technician_edit' if back == 'payroll:technicians' else 'payroll:employee_edit'
            self.assertContains(self.client.get(reverse(edit, args=[e.pk])), reverse('payroll:employee_delete', args=[e.pk]))
            self.assertEqual(self.client.get(reverse('payroll:employee_delete', args=[e.pk])).status_code, 405)
            self.assertRedirects(self.client.post(reverse('payroll:employee_delete', args=[e.pk])), reverse(back))
            for page in (edit, 'payroll:employee_delete'):
                self.assertEqual(self.client.post(reverse(page, args=[e.pk])).status_code, 404, page)
        self.assertEqual(self.client.get(reverse('payroll:home')).context['rows'], [])
        self.assertEqual(list(self.client.get(reverse('payroll:home')).context['no_file']), [])
        self.assertEqual(self.client.get(reverse('payroll:technicians')).context['rows'], [])
        for page in ('payroll:advances', 'payroll:incentives', 'payroll:payslip_new'):
            self.assertEqual(list(self.client.get(reverse(page)).context['employees']), [], page)
        self.assertFalse(User.objects.filter(username__in=('desk', 'saeed')).exists())

    def test_a_person_with_open_money_is_not_deleted(self):
        from django.utils import timezone
        from apps.finance.services import default_cashbox
        from apps.payroll import services
        self.client.post(self.url, dict(self.base, name='مدين', access='advisor', username='desk', password='Strong-pass-77'))
        e = Employee.objects.get()
        services.create_advance(self.ws, self.owner, e, 100, timezone.localdate(), default_cashbox(self.ws.pk, 'cash'))
        r = self.client.post(reverse('payroll:employee_delete', args=[e.pk]), follow=True)
        self.assertRedirects(r, reverse('payroll:employee_edit', args=[e.pk]))
        self.assertContains(r, 'لا يمكن الحذف')
        e.refresh_from_db()
        self.assertIsNone(e.deleted_at)
        self.assertTrue(e.user.is_active)

    def test_account_without_a_file_is_completed_on_its_own_page(self):
        u = User.objects.create_user('old', password='pass123', workshop=self.ws, role='advisor')
        url = self.url + f'?account={u.pk}'
        self.assertContains(self.client.get(reverse('payroll:home')), url)
        self.assertRedirects(self.client.post(url, dict(self.base)), reverse('payroll:home'))
        self.assertEqual(Employee.objects.get().user, u)

    def test_technicians_screen_renders_with_month_navigation(self):
        self.client.post(reverse('payroll:technician_new'), dict(self.base, username='saeed', password='Strong-pass-77'))
        r = self.client.get(reverse('payroll:technicians'))
        self.assertContains(r, 'saeed')
        self.assertContains(self.client.get(reverse('payroll:technicians') + '?month=2025-01'), 'month=2025-02')
