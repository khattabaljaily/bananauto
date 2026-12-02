import re
import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import ActivityLog
from apps.workorders.tests import make_shop
from . import services
from .middleware import IMPERSONATOR_KEY
from .models import AdminLog, Broadcast, PlatformSettings, QuoteRequest, SubscriptionPayment, Ticket


def today():
    return timezone.localdate()


class Base(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.ws2, self.owner2, _, _ = make_shop('B')
        self.root = User.objects.create_superuser('root', password='pass123')

    def staff(self, *perms, username='helper'):
        return User.objects.create_user(username, password='pass123', platform_perms=list(perms))

    def expire(self, ws, days_ago):
        ws.subscription_ends = today() - timedelta(days=days_ago)
        ws.save(update_fields=['subscription_ends'])


class PaymentRulesTests(Base):
    def test_add_months_clamps_to_month_end(self):
        self.assertEqual(services.add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(services.add_months(date(2026, 11, 15), 3), date(2027, 2, 15))

    def test_payment_extends_from_current_end_and_numbers_by_year(self):
        self.ws.subscription_ends = today() + timedelta(days=10)
        self.ws.save()
        p1 = services.record_payment(self.ws, self.root, Decimal('300'), 1)
        self.assertEqual(p1.period_start, today() + timedelta(days=11))
        self.assertEqual(p1.period_end, services.add_months(p1.period_start, 1) - timedelta(days=1))
        p2 = services.record_payment(self.ws, self.root, Decimal('900'), 3)
        self.assertEqual(p2.period_start, p1.period_end + timedelta(days=1))
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.subscription_ends, p2.period_end)
        self.assertEqual((p1.number, p2.number), (f'BA-{today().year}-0001', f'BA-{today().year}-0002'))

    def test_payment_after_expiry_starts_today(self):
        self.expire(self.ws, 20)
        p = services.record_payment(self.ws, self.root, Decimal('100'), 1)
        self.assertEqual(p.period_start, today())

    def test_void_gives_the_months_back_newest_first(self):
        old_end = today() + timedelta(days=3)
        self.ws.subscription_ends = old_end
        self.ws.save()
        p1 = services.record_payment(self.ws, self.root, Decimal('100'), 1)
        p2 = services.record_payment(self.ws, self.root, Decimal('100'), 1)
        with self.assertRaises(services.CannotVoid):
            services.void_payment(p1, self.root, 'wrong')
        services.void_payment(p2, self.root, 'duplicate')
        services.void_payment(p1, self.root, 'wrong')
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.subscription_ends, old_end)
        self.assertEqual(SubscriptionPayment.objects.filter(voided_at__isnull=False).count(), 2)   # kept, marked
        with self.assertRaises(services.CannotVoid):
            services.void_payment(p1, self.root, 'again')

    def test_states(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'grace_days': 7})
        self.ws.subscription_ends = today()
        self.ws.save()
        self.assertEqual(services.state(self.ws), 'trial')
        services.record_payment(self.ws, self.root, Decimal('1'), 1)
        self.ws.refresh_from_db()
        self.assertEqual(services.state(self.ws), 'active')
        self.expire(self.ws, 7)
        self.assertEqual(services.state(self.ws), 'grace')
        self.expire(self.ws, 8)
        self.assertEqual(services.state(self.ws), 'locked')
        self.ws.is_active = False
        self.assertEqual(services.state(self.ws), 'suspended')

    def test_console_records_and_voids_through_the_screens(self):
        self.client.login(username='root', password='pass123')
        r = self.client.post(reverse('platform:payment_new'), {'workshop': self.ws.pk, 'amount': '450', 'currency': 'QAR', 'months': '3',
                                                               'method': 'bank', 'paid_on': today().isoformat(), 'reference': 'TR-1', 'note': ''})
        p = SubscriptionPayment.objects.get()
        self.assertRedirects(r, reverse('platform:receipt', args=[p.pk]))
        self.assertContains(self.client.get(reverse('platform:receipt', args=[p.pk])), p.number)
        self.assertTrue(AdminLog.objects.filter(action='payment', workshop=self.ws).exists())
        self.client.post(reverse('platform:payment_void', args=[p.pk]), {'reason': 'test'})
        p.refresh_from_db()
        self.assertTrue(p.is_void)
        self.assertContains(self.client.get(reverse('platform:payments')), 'ملغاة')


class ExpiryRulesTests(Base):
    def test_grace_is_read_only(self):
        self.expire(self.ws, 2)
        self.client.login(username='u_A', password='pass123')
        r = self.client.get(reverse('customers:list'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(self.client.get('/'), 'يمكنك التصفح والطباعة فقط')
        n = self.c.__class__.objects.count()
        r = self.client.post(reverse('customers:create'), {'name': 'X', 'phone': '5555'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.__class__.objects.count(), n)
        # support stays writable
        self.client.post(reverse('support_new'), {'subject': 'Renew', 'body': 'please'})
        self.assertEqual(Ticket.objects.filter(workshop=self.ws).count(), 1)

    def test_locked_leads_to_subscription_page(self):
        self.expire(self.ws, 30)
        self.client.login(username='u_A', password='pass123')
        self.assertRedirects(self.client.get(reverse('orders:list')), reverse('subscription'))
        self.assertContains(self.client.get(reverse('subscription')), 'أُقفل الحساب')
        self.assertEqual(self.client.get(reverse('support')).status_code, 200)
        self.client.login(username='u_B', password='pass123')      # other workshops are not affected
        self.assertEqual(self.client.get(reverse('orders:list')).status_code, 200)

    def test_payment_unlocks(self):
        self.expire(self.ws, 30)
        services.record_payment(self.ws, self.root, Decimal('100'), 1)
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.get(reverse('orders:list')).status_code, 200)

    def test_maintenance_blocks_workshops_not_staff(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'maintenance_mode': True, 'maintenance_message': 'back at 5'})
        self.client.login(username='u_A', password='pass123')
        r = self.client.get('/')
        self.assertEqual(r.status_code, 503)
        self.assertContains(r, 'back at 5', status_code=503)
        self.client.login(username='root', password='pass123')
        self.assertEqual(self.client.get(reverse('platform:home')).status_code, 200)

    def test_announcement_bar(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'announcement_active': True, 'announcement_text': 'New invoices screen'})
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get('/'), 'New invoices screen')


class AccessTests(Base):
    def test_workshop_users_never_enter_the_console(self):
        self.client.login(username='u_A', password='pass123')
        for name in ('platform:home', 'platform:workshops', 'platform:payments', 'platform:tickets', 'platform:staff', 'platform:settings', 'platform:backups'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_staff_see_only_their_sections(self):
        self.staff('billing')
        self.client.login(username='helper', password='pass123')
        self.assertRedirects(self.client.get('/'), reverse('platform:home'))
        self.assertEqual(self.client.get(reverse('platform:payments')).status_code, 200)
        for name in ('platform:workshops', 'platform:tickets', 'platform:settings', 'platform:staff', 'platform:broadcasts'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.post(reverse('platform:login_as', args=[self.ws.pk]), {'password': 'pass123'}).status_code, 403)

    def test_only_the_platform_owner_manages_staff(self):
        self.client.login(username='root', password='pass123')
        r = self.client.post(reverse('platform:staff_new'), {'first_name': 'Sara', 'username': 'sara', 'email': '', 'phone': '',
                                                             'is_active': 'on', 'perms': ['support', 'broadcasts'], 'password': 'Strong-pass-91'})
        self.assertRedirects(r, reverse('platform:staff'))
        sara = User.objects.get(username='sara')
        self.assertEqual((sara.workshop_id, sara.is_staff, sara.platform_perms), (None, False, ['support', 'broadcasts']))
        self.assertTrue(sara.is_platform_staff)
        # workshop users cannot be opened through the staff screen
        self.assertEqual(self.client.get(reverse('platform:staff_edit', args=[self.owner.pk])).status_code, 404)
        self.client.login(username='sara', password='Strong-pass-91')
        self.assertEqual(self.client.get(reverse('platform:staff')).status_code, 403)
        self.assertEqual(self.client.get(reverse('platform:tickets')).status_code, 200)

    def test_staff_without_sections_is_not_platform_staff(self):
        User.objects.create_user('nobody', password='pass123')
        self.client.login(username='nobody', password='pass123')
        self.assertEqual(self.client.get(reverse('platform:home')).status_code, 403)

    def test_backup_download_rejects_paths(self):
        self.client.login(username='root', password='pass123')
        self.assertEqual(self.client.get(reverse('platform:backup_download', args=['banan-x.json.gz'])).status_code, 404)
        self.assertEqual(self.client.get('/platform/backups/..%2Fsecrets.json/').status_code, 404)


class LoginAsTests(Base):
    def test_needs_password_and_returns(self):
        self.client.login(username='root', password='pass123')
        r = self.client.post(reverse('platform:login_as', args=[self.ws.pk]), {'password': 'wrong'})
        self.assertRedirects(r, reverse('platform:workshop', args=[self.ws.pk]))
        self.assertNotIn(IMPERSONATOR_KEY, self.client.session)
        r = self.client.post(reverse('platform:login_as', args=[self.ws.pk]), {'password': 'pass123'})
        self.assertRedirects(r, reverse('dashboard'))
        self.assertEqual(self.client.session[IMPERSONATOR_KEY], self.root.pk)
        self.assertContains(self.client.get('/'), 'العودة إلى لوحة المنصة')
        self.assertTrue(ActivityLog.objects.filter(workshop=self.ws, action='platform_login', target='root').exists())
        self.assertTrue(AdminLog.objects.filter(action='login_as', workshop=self.ws).exists())
        r = self.client.get(reverse('platform:login_as_return'))
        self.assertRedirects(r, reverse('platform:workshop', args=[self.ws.pk]))
        self.assertNotIn(IMPERSONATOR_KEY, self.client.session)

    def test_admin_inside_a_locked_workshop_is_not_blocked(self):
        self.expire(self.ws, 30)
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:login_as', args=[self.ws.pk]), {'password': 'pass123'})
        self.assertEqual(self.client.get(reverse('orders:list')).status_code, 200)

    def test_return_without_impersonation_does_nothing(self):
        self.client.login(username='u_A', password='pass123')
        self.assertRedirects(self.client.get(reverse('platform:login_as_return')), reverse('dashboard'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.owner.pk)


class SupportTests(Base):
    def test_ticket_round_trip(self):
        self.client.login(username='u_A', password='pass123')
        self.client.post(reverse('support_new'), {'subject': 'Printer', 'body': 'invoice cut off'})
        t = Ticket.objects.get()
        self.assertEqual(t.status, 'open')
        self.client.login(username='root', password='pass123')
        self.assertContains(self.client.get(reverse('platform:tickets')), 'Printer')
        self.client.post(reverse('platform:ticket', args=[t.pk]), {'body': 'Use A4 margins'})
        t.refresh_from_db()
        self.assertEqual(t.status, 'answered')
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get(reverse('support_ticket', args=[t.pk])), 'Use A4 margins')
        self.client.post(reverse('support_ticket', args=[t.pk]), {'body': 'thanks, works'})
        t.refresh_from_db()
        self.assertEqual((t.status, t.messages.count()), ('open', 3))

    def test_other_workshop_cannot_open_a_ticket(self):
        t = Ticket.objects.create(workshop=self.ws, subject='mine')
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.get(reverse('support_ticket', args=[t.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('support_close', args=[t.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('support')), 'mine')

    def test_quote_page(self):
        r = self.client.post(reverse('quote'), {'name': 'Ali', 'workshop_name': 'Fast Fix', 'phone': '+974 5555', 'city': 'Doha', 'message': '3 bays'})
        self.assertEqual(r.status_code, 200)
        self.client.post(reverse('quote'), {'name': 'Bot', 'workshop_name': 'Spam', 'phone': '1', 'website': 'http://x'})
        self.assertEqual(list(QuoteRequest.objects.values_list('workshop_name', flat=True)), ['Fast Fix'])

    def test_signup_can_be_closed(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'signup_open': False})
        self.assertContains(self.client.get(reverse('register')), 'التسجيل مغلق')
        self.client.post(reverse('register'), {'workshop_name': 'New', 'username': 'newbie', 'password1': 'Garage-key-2026', 'password2': 'Garage-key-2026'})
        self.assertFalse(User.objects.filter(username='newbie').exists())

    def test_trial_length_follows_settings(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'trial_days': 30})
        self.client.post(reverse('register'), {'workshop_name': 'New', 'username': 'newbie', 'password1': 'Garage-key-2026', 'password2': 'Garage-key-2026'})
        self.assertEqual(User.objects.get(username='newbie').workshop.subscription_ends, today() + timedelta(days=30))


class BroadcastTests(Base):
    def test_selected_workshops_only_and_read_tracking(self):
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:broadcasts'), {'title': 'Update', 'body': 'New reports', 'level': 'info',
                                                          'audience': 'selected', 'workshops': [self.ws.pk]})
        b = Broadcast.objects.get()
        self.assertEqual(list(b.workshops.all()), [self.ws])
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.get('/').context['news_unread'], 1)
        self.assertContains(self.client.get(reverse('news')), 'New reports')
        self.assertEqual(self.client.get('/').context['news_unread'], 0)
        self.client.login(username='u_B', password='pass123')
        self.assertNotContains(self.client.get(reverse('news')), 'New reports')

    def test_all_goes_to_active_workshops(self):
        self.ws2.is_active = False
        self.ws2.save()
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:broadcasts'), {'title': 'T', 'body': 'B', 'level': 'warning', 'audience': 'all'})
        self.assertEqual(list(Broadcast.objects.get().workshops.all()), [self.ws])


class ReceiptAccessTests(Base):
    def test_workshop_sees_only_its_receipts(self):
        p = services.record_payment(self.ws, self.root, Decimal('200'), 2)
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get(reverse('subscription')), p.number)
        self.assertContains(self.client.get(reverse('my_receipt', args=[p.pk])), '200')
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.get(reverse('my_receipt', args=[p.pk])).status_code, 404)


class ConsolePagesTests(Base):
    """Every console page renders, in Arabic and in English (no Arabic left in the English UI)."""
    ALLOWED = ('قطر', 'قطـر')

    def leaks(self, html):
        html = re.sub(r'<(script|style)\b.*?</\1>', '', html, flags=re.S)
        html = re.sub(r'<svg\b.*?</svg>', '', html, flags=re.S)
        html = re.sub(r'<form class="langsw".*?</form>', '', html, flags=re.S)
        for w in self.ALLOWED:
            html = html.replace(w, '')
        return re.findall(r'[^<>\n]{0,25}[؀-ۿ]+[^<>\n]{0,25}', html)

    def data(self):
        p = services.record_payment(self.ws, self.root, Decimal('150'), 1)
        services.void_payment(services.record_payment(self.ws, self.root, Decimal('150'), 1), self.root, 'dup')
        t = Ticket.objects.create(workshop=self.ws, subject='Help', created_by=self.owner)
        t.messages.create(author=self.owner, body='hi')
        t.messages.create(author=self.root, body='hello', from_platform=True)
        QuoteRequest.objects.create(name='Ali', workshop_name='Fix', phone='1')
        b = Broadcast.objects.create(title='T', body='B', created_by=self.root)
        b.workshops.add(self.ws)
        helper = self.staff('support')
        from apps.core.models import Workshop
        pend = Workshop.objects.create(name='Pending Co', phone='5', approved=False)        # a sign-up waiting on the overview
        User.objects.create_user('pend', password='pass123', workshop=pend)
        services.log(self.root, 'payment', self.ws, 'x')
        self.expire(self.ws2, 3)
        return p, t, helper

    def console_urls(self, p, t, helper):
        return [reverse('platform:home'), reverse('platform:workshops'), reverse('platform:workshops') + '?state=grace',
                reverse('platform:workshop_new'), reverse('platform:workshop', args=[self.ws.pk]), reverse('platform:payments'),
                reverse('platform:payment_new'), reverse('platform:payment_new') + f'?ws={self.ws.pk}', reverse('platform:receipt', args=[p.pk]),
                reverse('platform:reports'), reverse('platform:ai'), reverse('platform:tickets'), reverse('platform:tickets') + '?status=all',
                reverse('platform:ticket', args=[t.pk]), reverse('platform:quotes'), reverse('platform:broadcasts'), reverse('platform:staff'),
                reverse('platform:staff_new'), reverse('platform:staff_edit', args=[helper.pk]), reverse('platform:settings'),
                reverse('platform:log'), reverse('platform:backups'), reverse('platform:plates')]

    def workshop_urls(self, p, t):
        return [reverse('subscription'), reverse('my_receipt', args=[p.pk]), reverse('support'), reverse('support_new'),
                reverse('support_ticket', args=[t.pk]), reverse('news'), '/']

    def test_all_pages_render_in_arabic(self):
        p, t, helper = self.data()
        self.client.login(username='root', password='pass123')
        for u in self.console_urls(p, t, helper):
            self.assertEqual(self.client.get(u).status_code, 200, u)
        self.client.login(username='u_A', password='pass123')
        for u in self.workshop_urls(p, t):
            self.assertEqual(self.client.get(u).status_code, 200, u)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('quote')).status_code, 200)

    def test_no_arabic_in_english(self):
        p, t, helper = self.data()
        PlatformSettings.objects.update_or_create(pk=1, defaults={'contact_whatsapp': '97450000000'})
        bad = []
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        for u in self.console_urls(p, t, helper):
            if u == reverse('platform:plates'):
                continue    # plate artwork and the stored Arabic plate names are data, not UI
            bad += [(u, m) for m in self.leaks(self.client.get(u).content.decode())]
        self.client.login(username='u_A', password='pass123')
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        self.expire(self.ws, 2)    # grace banner
        for u in self.workshop_urls(p, t):
            bad += [(u, m) for m in self.leaks(self.client.get(u).content.decode())]
        self.client.login(username='pend', password='pass123')            # the waiting-for-approval page
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        bad += [('pending', m) for m in self.leaks(self.client.get('/').content.decode())]
        self.client.logout()
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        bad += [('quote', m) for m in self.leaks(self.client.get(reverse('quote')).content.decode())]
        PlatformSettings.objects.update_or_create(pk=1, defaults={'signup_open': False})
        bad += [('register', m) for m in self.leaks(self.client.get(reverse('register')).content.decode())]
        self.assertEqual(bad, [])


class DeleteWorkshopTests(Base):
    def full_workshop(self):
        """A workshop with money in it: delivered order, invoice, payment, cash boxes, staff, an advance and a pay slip."""
        from apps.billing.models import Invoice, Payment
        from apps.core.test_ops import order
        from apps.finance.services import default_cashbox
        from apps.payroll import services as pay
        from apps.payroll.models import Employee
        from apps.workorders.models import WorkOrderItem
        o = order(self.ws, self.c, self.v, status='delivered', odometer=1000)
        WorkOrderItem.objects.create(order=o, kind='labor', description='Work', quantity=1, unit_price=100)
        inv = Invoice.objects.create(workshop=self.ws, order=o)
        Payment.objects.create(invoice=inv, amount=40, method='cash')
        emp = Employee.objects.create(workshop=self.ws, name='Sam', job_title='Mechanic', pay_type='monthly', rate=500)
        day = today().replace(day=1)
        cb = default_cashbox(self.ws.pk, 'cash')
        adv = pay.create_advance(self.ws, self.owner, emp, 50, day, cb, 'rent')
        slip = pay.create_payslip(self.ws, self.owner, emp, day, day, 500, cb, advance_ids=[adv.pk])
        pay.pay_payslip(slip)
        from apps.core.models import Expense
        from apps.inventory.models import Part, Supplier, move_stock, reverse_movement
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        part = Part.objects.create(workshop=self.ws, name='Filter', quantity=0, min_quantity=1)
        reverse_movement(move_stock(part, 5, 'purchase', unit_cost=4, supplier=sup))     # a reversed pair in the ledger and the stock trail
        move_stock(part, 3, 'purchase', unit_cost=4, supplier=sup)
        Expense.objects.create(workshop=self.ws, category='rent', amount=10, date=today(), cashbox=cb)
        from apps.billing.models import Payment as P
        P.objects.filter(invoice=inv).first().delete()                                    # a cancelled payment: reversal entries

    def post(self, ws, name=None, password='pass123'):
        return self.client.post(reverse('platform:workshop_delete', args=[ws.pk]), {'name': name if name is not None else ws.name, 'password': password})

    def test_deletes_everything_keeps_payment_history_and_saves_a_zip(self):
        from apps.core.models import Workshop
        from apps.customers.models import Customer
        self.full_workshop()
        services.record_payment(self.ws, self.root, Decimal('300'), 1)
        with tempfile.TemporaryDirectory() as tmp, override_settings(BASE_DIR=tmp):
            self.client.login(username='root', password='pass123')
            r = self.post(self.ws)
            self.assertRedirects(r, reverse('platform:workshops'))
            import os
            kept = os.listdir(os.path.join(tmp, 'backups', 'deleted-workshops'))
        self.assertEqual(len(kept), 1)
        self.assertFalse(Workshop.objects.filter(pk=self.ws.pk).exists())
        self.assertFalse(User.objects.filter(username='u_A').exists())
        self.assertFalse(Customer.objects.filter(name='عميل', workshop_id=self.ws.pk).exists())
        self.assertTrue(Workshop.objects.filter(pk=self.ws2.pk).exists())           # others untouched
        self.assertTrue(User.objects.filter(username='u_B').exists())
        p = SubscriptionPayment.objects.get()                                       # revenue history survives, by name
        self.assertEqual((p.workshop_id, p.label), (None, 'A'))
        from apps.finance.models import Cashbox, Entry
        from apps.inventory.models import Part, StockMovement
        from apps.payroll.models import Employee
        from apps.workorders.models import WorkOrder
        self.assertEqual([m.objects.filter(**{f: self.ws.pk}).count() for m, f in
                          ((Entry, 'workshop_id'), (Cashbox, 'workshop_id'), (Employee, 'workshop_id'), (WorkOrder, 'workshop_id'),
                           (Part, 'workshop_id'), (StockMovement, 'part__workshop_id'))], [0] * 6)
        self.assertTrue(AdminLog.objects.filter(action='workshop_delete', workshop_name='').exists())
        self.assertContains(self.client.get(reverse('platform:payments')), 'ورشة محذوفة')
        self.assertContains(self.client.get(reverse('platform:receipt', args=[p.pk])), 'A')
        self.assertEqual(self.client.get(reverse('platform:reports')).status_code, 200)
        self.assertEqual(self.client.get(reverse('platform:home')).status_code, 200)

    def test_wrong_password_or_name_deletes_nothing(self):
        from apps.core.models import Workshop
        with tempfile.TemporaryDirectory() as tmp, override_settings(BASE_DIR=tmp):
            self.client.login(username='root', password='pass123')
            self.post(self.ws, password='nope')
            self.post(self.ws, name='something else')
            self.post(self.ws, name='')
        self.assertTrue(Workshop.objects.filter(pk=self.ws.pk).exists())
        self.assertFalse(AdminLog.objects.filter(action='workshop_delete').exists())

    def test_only_the_superuser_can_delete(self):
        from apps.core.models import Workshop
        self.staff('workshops', 'billing', 'system', 'login_as')
        self.client.login(username='helper', password='pass123')
        self.assertEqual(self.post(self.ws).status_code, 403)
        self.assertNotContains(self.client.get(reverse('platform:workshop', args=[self.ws.pk])), 'حذف الورشة')
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.post(self.ws).status_code, 403)
        self.assertTrue(Workshop.objects.filter(pk=self.ws.pk).exists())
        self.client.login(username='root', password='pass123')
        self.assertContains(self.client.get(reverse('platform:workshop', args=[self.ws.pk])), 'حذف الورشة')


class SignupApprovalTests(Base):
    REG = {'workshop_name': 'New Co', 'username': 'newbie', 'password1': 'Garage-key-2026', 'password2': 'Garage-key-2026', 'phone': '555'}

    def register(self):
        self.client.post(reverse('register'), self.REG)
        return User.objects.get(username='newbie').workshop

    def test_new_account_waits_for_approval_by_default(self):
        w = self.register()
        self.assertFalse(w.approved)
        self.assertEqual(services.state(w), 'pending')
        for url in ('/', reverse('orders:list'), reverse('customers:list')):
            self.assertContains(self.client.get(url), 'وصلنا طلب تسجيلك', status_code=403)
        self.assertEqual(self.client.get(reverse('support')).status_code, 200)       # can still write to Banan
        self.assertEqual(self.client.get(reverse('platform:workshops')).status_code, 403)

    def test_approve_opens_it_and_starts_the_trial_now(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'trial_days': 21})
        w = self.register()
        Workshop = type(w)
        Workshop.objects.filter(pk=w.pk).update(subscription_ends=today() - timedelta(days=5))   # it waited longer than the trial
        self.client.login(username='root', password='pass123')
        self.assertContains(self.client.get(reverse('platform:home')), 'New Co')
        self.client.post(reverse('platform:workshop_approve', args=[w.pk]))
        w.refresh_from_db()
        self.assertEqual((w.approved, w.subscription_ends), (True, today() + timedelta(days=21)))
        self.assertTrue(AdminLog.objects.filter(action='workshop_approve', workshop=w).exists())
        self.client.login(username='newbie', password='Garage-key-2026')
        self.assertEqual(self.client.get(reverse('orders:list')).status_code, 200)
        self.client.login(username='root', password='pass123')
        self.assertEqual(self.client.post(reverse('platform:workshop_approve', args=[w.pk])).status_code, 404)  # already approved

    def test_reject_removes_the_request_only(self):
        w = self.register()
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:workshop_reject', args=[w.pk]))
        self.assertFalse(type(w).objects.filter(pk=w.pk).exists())
        self.assertFalse(User.objects.filter(username='newbie').exists())
        self.assertTrue(AdminLog.objects.filter(action='workshop_reject').exists())
        self.assertEqual(self.client.post(reverse('platform:workshop_reject', args=[self.ws.pk])).status_code, 404)  # approved ones are never rejected
        self.assertTrue(type(w).objects.filter(pk=self.ws.pk).exists())

    def test_setting_off_opens_it_straight_away(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'signup_approval': False})
        w = self.register()
        self.assertTrue(w.approved)
        self.assertEqual(self.client.get(reverse('orders:list')).status_code, 200)

    def test_only_staff_with_the_workshops_section_decide(self):
        w = self.register()
        self.staff('billing')
        self.client.login(username='helper', password='pass123')
        self.assertEqual(self.client.post(reverse('platform:workshop_approve', args=[w.pk])).status_code, 403)
        self.client.login(username='newbie', password='Garage-key-2026')
        self.assertEqual(self.client.post(reverse('platform:workshop_approve', args=[w.pk])).status_code, 403)
        w.refresh_from_db()
        self.assertFalse(w.approved)

    def test_existing_workshops_are_unaffected(self):
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.get(reverse('orders:list')).status_code, 200)


class OverviewChartsTests(Base):
    def test_charts_have_the_right_numbers(self):
        services.record_payment(self.ws, self.root, Decimal('300'), 1)
        services.record_payment(self.ws2, self.root, Decimal('200'), 1)
        void = services.record_payment(self.ws2, self.root, Decimal('999'), 1)
        services.void_payment(void, self.root, 'oops')                       # cancelled money is not revenue
        self.client.login(username='root', password='pass123')
        c = self.client.get(reverse('platform:home')).context['charts']
        self.assertEqual((c['rev']['total'], c['cur']), (500.0, 'QAR'))
        self.assertEqual(len(c['rev']['bars']), 12)
        self.assertEqual(c['ring_total'], 2)
        self.assertEqual(sum(g['n'] for g in c['ring']), 2)
        self.assertEqual(c['new_ws']['total'], 2)                            # both workshops were created this month
        self.assertEqual(c['orders']['total'], 0)

    def test_empty_platform_still_renders(self):
        from apps.core.models import Workshop
        Workshop.objects.all().delete()
        self.client.login(username='root', password='pass123')
        r = self.client.get(reverse('platform:home'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'pch-note')
        self.assertNotContains(r, 'pch-svg')   # nothing to draw: no empty chart frames

    def test_staff_without_billing_do_not_get_revenue(self):
        self.staff('workshops')
        self.client.login(username='helper', password='pass123')
        r = self.client.get(reverse('platform:home'))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'BA-')


class WorkshopMailTests(Base):
    """E-mails to the new subscriber: received, activated, rejected, payment, suspension; never a broken page without an address."""
    REG = {'workshop_name': 'New Co', 'username': 'newbie', 'password1': 'Garage-key-2026', 'password2': 'Garage-key-2026',
           'phone': '555', 'email': 'new@example.com'}

    def register(self, **extra):
        self.client.post(reverse('register'), {**self.REG, **extra})
        return User.objects.get(username='newbie').workshop

    def sent(self):
        from django.core import mail
        return [(m.to, m.subject, m.body) for m in mail.outbox]

    def test_sign_up_waiting_for_approval_gets_a_received_mail(self):
        self.register()
        (to, subject, body), = self.sent()
        self.assertEqual(to, ['new@example.com'])
        self.assertIn('استلمنا طلب', subject)
        self.assertIn('We received your sign-up request', subject)
        self.assertIn('New Co', body)
        self.assertIn('newbie', body)

    def test_open_sign_up_gets_a_welcome_mail_with_the_trial_end(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={'signup_approval': False, 'trial_days': 10})
        w = self.register()
        (to, subject, body), = self.sent()
        self.assertIn('Welcome', subject)
        self.assertIn(str(w.subscription_ends), body)
        self.assertIn('/login/', body)

    def test_approve_sends_the_activation_mail(self):
        w = self.register()
        from django.core import mail
        mail.outbox.clear()
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:workshop_approve', args=[w.pk]))
        (to, subject, body), = self.sent()
        self.assertEqual(to, ['new@example.com'])
        self.assertIn('active', subject)
        w.refresh_from_db()
        self.assertIn(str(w.subscription_ends), body)

    def test_reject_still_mails_the_person_after_the_account_is_gone(self):
        w = self.register()
        from django.core import mail
        mail.outbox.clear()
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:workshop_reject', args=[w.pk]))
        (to, subject, body), = self.sent()
        self.assertEqual(to, ['new@example.com'])
        self.assertIn('New Co', body)

    def test_no_address_means_no_mail_and_no_error(self):
        w = self.register(email='')
        self.assertTrue(w.pk)
        self.assertEqual(self.sent(), [])
        self.client.login(username='root', password='pass123')
        self.assertEqual(self.client.post(reverse('platform:workshop_approve', args=[w.pk])).status_code, 302)
        self.assertEqual(self.sent(), [])

    def test_a_broken_mail_server_does_not_break_the_page(self):
        from unittest import mock
        with mock.patch('apps.core.mail.send_mail', side_effect=OSError('smtp down')):
            w = self.register()
        self.assertTrue(w.pk)

    def test_payment_and_suspension_mails(self):
        self.owner.email = 'owner@example.com'
        self.owner.save()
        from django.core import mail
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:payment_new'), {'workshop': self.ws.pk, 'amount': '300', 'months': 1,
                                                          'currency': self.ws.currency, 'method': 'bank', 'paid_on': today().isoformat()})
        self.assertTrue(any('payment' in s for _t, s, _b in self.sent()))
        mail.outbox.clear()
        self.client.post(reverse('platform:toggle', args=[self.ws.pk]))
        self.assertTrue(any('suspended' in s for _t, s, _b in self.sent()))
