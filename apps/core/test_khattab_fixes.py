"""Khattab Test 2026-12-01: one permanent test per finding, so none of them comes back (docs/KHATTAB-TEST-2026-12-01.md)."""
import io
import logging
import logging.handlers
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import LoginFailure, User
from apps.billing.models import Invoice
from apps.core.images import reencode
from apps.core.net import client_ip
from apps.core.templatetags.money import money
from apps.customers.models import BookingRequest
from apps.finance.services import default_cashbox
from apps.workorders import ai
from apps.workorders.models import OrderPhoto, WorkOrder, WorkOrderItem
from apps.workorders.tests import make_shop

PASSWORD = 'Strong-pass-77'


def jpeg_with_gps(tail=b''):
    im = Image.new('RGB', (64, 48), (200, 30, 30))
    exif = Image.Exif()
    exif[0x8825] = {1: 'N', 2: (25.0, 17.0, 10.0), 3: 'E', 4: (51.0, 31.0, 5.0)}
    buf = io.BytesIO()
    im.save(buf, 'JPEG', exif=exif)
    return buf.getvalue() + tail


class Shop(TestCase):
    def setUp(self):
        cache.clear()
        self.ws, self.owner, self.cust, self.v = make_shop('KT')
        self.owner.set_password(PASSWORD)
        self.owner.save()
        self.client.login(username='u_KT', password=PASSWORD)


class ClientAddressTests(TestCase):
    """KT-01 / KT-03: the address comes from our proxy only."""

    def _req(self, **meta):
        return type('R', (), {'META': {'REMOTE_ADDR': '10.0.0.9', **meta}})()

    def test_client_headers_are_ignored_by_default(self):
        r = self._req(HTTP_CF_CONNECTING_IP='1.2.3.4', HTTP_X_FORWARDED_FOR='5.6.7.8')
        self.assertEqual(client_ip(r), '10.0.0.9')

    @override_settings(CLIENT_IP_HEADER='HTTP_X_REAL_IP')
    def test_the_proxy_header_is_used_when_configured(self):
        r = self._req(HTTP_X_REAL_IP='7.7.7.7', HTTP_CF_CONNECTING_IP='1.2.3.4')
        self.assertEqual(client_ip(r), '7.7.7.7')


class SignInLimitTests(Shop):
    def test_fake_addresses_do_not_lift_the_limit(self):
        c = Client()
        blocked_at = None
        for i in range(30):
            r = c.post(reverse('login'), {'username': 'u_KT', 'password': f'bad{i}'},
                       HTTP_CF_CONNECTING_IP=f'10.9.0.{i}', HTTP_X_FORWARDED_FOR=f'10.8.0.{i}')
            if 'محاولات خاطئة كثيرة' in r.content.decode():
                blocked_at = i + 1
                break
        self.assertIsNotNone(blocked_at)
        self.assertLessEqual(blocked_at, 6)            # the headers are ignored: same address, 5 tries

    def test_many_real_addresses_hit_the_per_account_ceiling(self):
        for i in range(20):
            LoginFailure.objects.create(username='u_kt', ip=f'10.1.0.{i}')
        r = Client(REMOTE_ADDR='10.2.0.1').post(reverse('login'), {'username': 'u_KT', 'password': PASSWORD})
        self.assertIn('محاولات خاطئة كثيرة', r.content.decode())    # even the right password waits


class BookingLimitTests(Shop):
    def test_fake_forwarded_for_does_not_lift_the_booking_limit(self):
        self.ws.public_enabled, self.ws.slug, self.ws.approved = True, 'kt-shop', True
        self.ws.subscription_ends = timezone.localdate() + timedelta(days=30)
        self.ws.save()
        day = (timezone.localdate() + timedelta(days=2)).isoformat()
        c = Client()
        for i in range(12):
            c.post(f'/w/{self.ws.slug}/', {'name': f'n{i}', 'phone': '55123456', 'plate': f'77{i:03d}',
                                           'preferred_date': day}, HTTP_X_FORWARDED_FOR=f'10.7.0.{i}')
        self.assertLess(BookingRequest.objects.filter(workshop=self.ws).count(), 12)


class CsrfPageTests(TestCase):
    def test_failed_csrf_shows_the_product_page(self):
        r = Client(enforce_csrf_checks=True).post(reverse('login'), {'username': 'a', 'password': 'b'})
        self.assertEqual(r.status_code, 403)
        body = r.content.decode()
        self.assertIn('انتهت صلاحية هذه الصفحة', body)
        self.assertNotIn('DEBUG', body)


class PasswordPolicyTests(TestCase):
    def test_weak_passwords_are_refused(self):
        for weak in ('123456', '12345678', 'password', 'qwerty123'):
            with self.assertRaises(ValidationError):
                validate_password(weak)
        validate_password(PASSWORD)


class AiCapacityTests(Shop):
    def test_one_call_per_workshop_and_a_platform_cap(self):
        self.ws.ai_monthly_limit = 100
        self.ws.save()
        with ai.slot(self.ws):
            with self.assertRaises(ai.DiagnosisError):
                with ai.slot(self.ws):
                    pass
        other = [make_shop(f'O{i}')[0] for i in range(ai.AI_SLOTS + 1)]
        for w in other:
            w.ai_monthly_limit = 100
            w.save()
        held = [ai.slot(w) for w in other[:ai.AI_SLOTS]]
        for h in held:
            h.__enter__()
        with self.assertRaises(ai.DiagnosisError):
            with ai.slot(other[-1]):
                pass
        for h in held:
            h.__exit__(None, None, None)
        with ai.slot(other[-1]):        # freed again
            pass

    def test_provider_timeout_is_short(self):
        self.assertLessEqual(ai.AI_TIMEOUT, 45)
        self.assertLessEqual(ai.get_client().timeout, 45)


class HeadersTests(Shop):
    def test_security_headers_on_pages(self):
        r = self.client.get(reverse('dashboard'))
        self.assertIn("frame-ancestors 'none'", r['Content-Security-Policy'])
        self.assertIn("object-src 'none'", r['Content-Security-Policy'])
        self.assertIn('geolocation=(self)', r['Permissions-Policy'])

    def test_admin_address_comes_from_settings(self):
        self.assertEqual(resolve('/' + settings.ADMIN_URL).view_name, 'admin:index')


class ImageTests(Shop):
    def test_reencode_drops_gps_and_appended_bytes(self):
        data, ext = reencode(jpeg_with_gps(b'<script>alert(1)</script>'))
        self.assertEqual(ext, '.jpg')
        self.assertNotIn(b'<script', data)
        self.assertFalse(Image.open(io.BytesIO(data)).getexif().get(0x8825))
        self.assertIsNone(reencode(b'<html>not an image</html>'))

    def test_uploaded_order_photo_is_clean(self):
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.cust, vehicle=self.v, complaint='x')
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            f = SimpleUploadedFile('IMG_1.jpg', jpeg_with_gps(b'<script>x</script>'), content_type='image/jpeg')
            self.client.post(reverse('orders:photo_add', args=[o.pk]), {'image': f, 'stage': 'other'})
            photo = OrderPhoto.objects.get(order=o)
            raw = Path(photo.image.path).read_bytes()
            self.assertNotIn(b'<script', raw)
            self.assertFalse(Image.open(io.BytesIO(raw)).getexif().get(0x8825))


class CancelledInvoiceTests(Shop):
    def test_cancelled_invoice_offers_no_edit_and_no_balance(self):
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.cust, vehicle=self.v, complaint='x', status='approved')
        WorkOrderItem.objects.create(order=o, kind='labor', description='w', quantity=1, unit_price=10)
        inv = Invoice.objects.create(workshop=self.ws, order=o)
        WorkOrder.objects.filter(pk=o.pk).update(status='cancelled')
        body = self.client.get(reverse('invoices:detail', args=[inv.pk])).content.decode()
        self.assertNotIn(reverse('invoices:edit', args=[inv.pk]), body)
        self.assertIn('ملغاة', body)


class SignedInPagesTests(Shop):
    def test_login_and_register_send_a_signed_in_user_home(self):
        self.assertRedirects(self.client.get(reverse('login')), reverse('dashboard'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse('register')), reverse('dashboard'), fetch_redirect_response=False)


class LongListTests(Shop):
    def test_vehicle_history_shows_the_newest_visits_with_a_link_to_all(self):
        for i in range(25):
            WorkOrder.objects.create(workshop=self.ws, customer=self.cust, vehicle=self.v, complaint=f'visit {i}',
                                     status='delivered', number=i + 1)
        r = self.client.get(reverse('customers:vehicle_detail', args=[self.v.pk]))
        self.assertEqual(len(r.context['shown']), 20)
        self.assertIn('?all=1', r.content.decode())
        self.assertEqual(len(self.client.get(reverse('customers:vehicle_detail', args=[self.v.pk]) + '?all=1').context['shown']), 25)


class WordingTests(TestCase):
    def test_quick_reception_is_in_standard_arabic(self):
        text = (Path(settings.BASE_DIR) / 'templates/workorders/quick.html').read_text()
        self.assertNotIn('وش المشكلة', text)

    def test_amounts_in_messages_use_the_money_format(self):
        self.assertEqual(money(Decimal('1470.00')), '1,470')

    def test_fractions_never_break(self):
        for t in ('customers/packages.html', 'console/workshops.html'):
            self.assertIn('class="frac"', (Path(settings.BASE_DIR) / 'templates' / t).read_text())


class ErrorLogTests(TestCase):
    def test_request_errors_are_written_somewhere(self):
        # under tests the file handler is a NullHandler (tests raise errors on purpose); the wiring is what matters
        names = {h.name for h in logging.getLogger('django.request').handlers}
        self.assertTrue({'errors', 'console'} <= names)
        self.assertEqual(settings.LOGGING['loggers']['django.request']['level'], 'ERROR')
        self.assertIn('RotatingFileHandler', (Path(settings.BASE_DIR) / 'PROJECT/settings.py').read_text())


class BackupCopyTests(TestCase):
    def test_backup_is_copied_off_to_another_folder(self):
        with tempfile.TemporaryDirectory() as here, tempfile.TemporaryDirectory() as there:
            call_command('backup', dir=here, no_media=True, copy_to=there, stdout=io.StringIO())
            self.assertTrue(list(Path(there).glob('banan-*.json.gz')))


class BaysQueueTests(Shop):
    def test_waiting_column_is_capped_and_its_link_needs_orders_view(self):
        from apps.workorders.views import QUEUE_SHOWN
        for i in range(QUEUE_SHOWN + 3):
            WorkOrder.objects.create(workshop=self.ws, customer=self.cust, vehicle=self.v, complaint='w', number=i + 1,
                                     status='approved')
        r = self.client.get(reverse('orders:bays'))
        self.assertEqual(len(r.context['queue']), QUEUE_SHOWN)
        self.assertEqual(r.context['queue_total'], QUEUE_SHOWN + 3)
        self.assertIn(reverse('orders:list'), r.content.decode())
        viewer = User.objects.create_user('bays_only', password=PASSWORD, workshop=self.ws, role='advisor',
                                          workshop_perms=['bays.view'])
        c = Client()
        c.login(username='bays_only', password=PASSWORD)
        body = c.get(reverse('orders:bays')).content.decode()
        self.assertNotIn(f'href="{reverse("orders:list")}"', body)    # a link it would refuse is not offered


class TabletLayoutTests(TestCase):
    """KT-17: rows of filters and buttons wrap instead of overlapping at 761–991px (portrait tablet)."""

    def test_no_zero_basis_items_in_rows(self):
        bad = [str(p) for p in (Path(settings.BASE_DIR) / 'templates').rglob('*.html')
               if 'style="flex:0"' in p.read_text() or 'style="flex:0;' in p.read_text()]
        self.assertEqual(bad, [])      # flex:0 + the row's min-width made labels and buttons spill over their neighbours

    def test_tablet_button_rule_is_present(self):
        css = (Path(settings.BASE_DIR) / 'static/css/night.css').read_text()
        self.assertIn('@media(min-width:761px){main.page .pagehead>.inline>form .btn{width:auto}}', css)
        self.assertIn('.inline>.inline{min-width:fit-content}', css)


class OwnerDecisionsTests(Shop):
    """The owner's decisions of 2026-12-02."""

    def _cash(self):
        box = default_cashbox(self.ws.pk, 'cash')
        box.opening_balance = 5000
        box.save()
        return box

    def test_deleted_expense_of_an_earlier_month_is_its_own_line(self):
        from apps.core.models import Expense
        box = self._cash()
        today = timezone.localdate()
        last_month = (today.replace(day=1) - timedelta(days=1)).replace(day=10)
        self.client.post(reverse('expenses'), {'category': 'rent', 'amount': '800', 'date': last_month.isoformat(),
                                               'cashbox': box.pk, 'note': 'old'})
        e = Expense.objects.get(note='old')
        self.client.post(reverse('expense_delete', args=[e.pk]))
        month = f'{today:%Y-%m}'
        r = self.client.get(reverse('reports:overview') + f'?month={month}')
        self.assertEqual(r.context['expenses'], 0)              # not a negative expense of this month
        self.assertEqual(r.context['corrections'], Decimal('800'))
        self.assertIn('تصحيحات أشهر سابقة', r.content.decode())
        home = self.client.get(reverse('finance:home') + f'?month={month}')
        self.assertIn(('تصحيح مصروف شهر سابق', Decimal('800')), home.context['cash_in'])
        self.assertEqual(home.context['by_cat'], [])             # no "-800 rent" under this month's categories
        # an expense of THIS month that is deleted again simply disappears (it nets out)
        self.client.post(reverse('expenses'), {'category': 'rent', 'amount': '50', 'date': today.isoformat(),
                                               'cashbox': box.pk, 'note': 'new'})
        self.client.post(reverse('expense_delete', args=[Expense.objects.get(note='new').pk]))
        r = self.client.get(reverse('reports:overview') + f'?month={month}')
        self.assertEqual((r.context['expenses'], r.context['corrections']), (0, Decimal('800')))

    def test_net_profit_is_unchanged_by_the_split(self):
        box = self._cash()
        today = timezone.localdate()
        last_month = (today.replace(day=1) - timedelta(days=1)).replace(day=10)
        self.client.post(reverse('expenses'), {'category': 'rent', 'amount': '800', 'date': last_month.isoformat(),
                                               'cashbox': box.pk, 'note': 'old'})
        from apps.core.models import Expense
        self.client.post(reverse('expense_delete', args=[Expense.objects.get(note='old').pk]))
        r = self.client.get(reverse('reports:overview') + f'?month={today:%Y-%m}')
        self.assertEqual(r.context['net'], Decimal('800'))      # the money came back: it is a gain of this month

    def test_a_sign_in_lasts_one_working_day(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 12 * 3600)

    def test_hsts_covers_subdomains_when_behind_the_proxy(self):
        text = (Path(settings.BASE_DIR) / 'PROJECT/settings.py').read_text()
        self.assertIn("SECURE_HSTS_INCLUDE_SUBDOMAINS = bool(get_secret('SECURE_HSTS_INCLUDE_SUBDOMAINS', True))", text)
        self.assertNotIn('SECURE_HSTS_PRELOAD', text)           # a preload list cannot be undone quickly

    def test_without_the_price_permission_an_employee_cannot_add_a_labour_line(self):
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.cust, vehicle=self.v, complaint='x', number=1)
        User.objects.create_user('noprice', password=PASSWORD, workshop=self.ws, role='advisor',
                                 workshop_perms=['orders.view', 'orders.items'])
        c = Client()
        c.login(username='noprice', password=PASSWORD)
        c.post(reverse('orders:item_add', args=[o.pk]), {'kind': 'labor', 'description': 'w', 'quantity': '1',
                                                         'unit_price': '777', 'part': ''})
        self.assertFalse(WorkOrderItem.objects.filter(order=o).exists())

    def test_backup_says_when_no_copy_leaves_the_server(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as here:
            call_command('backup', dir=here, no_media=True, copy_to='', stdout=out)
        self.assertIn('no copy of this backup leaves the server', out.getvalue())
