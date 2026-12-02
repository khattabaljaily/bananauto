from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Invoice
from apps.core.models import Workshop
from apps.customers.models import BookingRequest
from apps.inventory.models import Part, StockMovement
from apps.workorders.models import Bay, WorkOrder, WorkOrderItem
from apps.workorders.tests import make_shop
from apps.workorders.test_creative import png
from apps.workorders.models import OrderTechnician


class PlatformTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.ws2, self.owner2, _, _ = make_shop('B')
        self.root = User.objects.create_superuser('root', password='pass123')

    def test_only_superuser_enters_platform(self):
        self.client.login(username='u_A', password='pass123')
        for name in ('platform:home',):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertEqual(self.client.get(reverse('platform:workshop', args=[self.ws2.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse('platform:toggle', args=[self.ws2.pk])).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('platform:home')).status_code, 302)  # to login

    def test_superuser_without_workshop_lands_on_platform(self):
        self.client.login(username='root', password='pass123')
        r = self.client.get('/')
        self.assertRedirects(r, reverse('platform:home'))
        page = self.client.get(reverse('platform:home'))
        page = self.client.get(reverse('platform:workshops'))
        self.assertContains(page, self.ws.name)
        self.assertContains(page, self.ws2.name)

    def test_suspend_blocks_tenant_but_keeps_data(self):
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:toggle', args=[self.ws.pk]))
        self.ws.refresh_from_db()
        self.assertFalse(self.ws.is_active)
        self.client.logout()
        self.client.login(username='u_A', password='pass123')
        r = self.client.get('/')
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, 'تم إيقاف حساب الورشة', status_code=403)
        self.assertEqual(self.c.__class__.objects.filter(workshop=self.ws).count(), 1)
        # the other workshop is untouched
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_extend_and_edit_limits(self):
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:extend', args=[self.ws.pk]), {'days': '30'})
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.subscription_ends, timezone.localdate() + timedelta(days=30))
        self.client.post(reverse('platform:workshop', args=[self.ws.pk]),
                         {'name': 'A2', 'ai_monthly_limit': '250', 'is_active': 'on', 'subscription_ends': '2030-01-01', 'notes': 'x'})
        self.ws.refresh_from_db()
        self.assertEqual((self.ws.name, self.ws.ai_monthly_limit), ('A2', 250))

    def test_register_starts_14_day_trial(self):
        self.client.post(reverse('register'), {'workshop_name': 'جديدة', 'username': 'newbie',
                                               'password1': 'Garage-key-2026', 'password2': 'Garage-key-2026'})
        w = User.objects.get(username='newbie').workshop
        self.assertEqual(w.subscription_ends, timezone.localdate() + timedelta(days=14))

    def test_expired_banner_for_owner(self):
        self.ws.subscription_ends = timezone.localdate() - timedelta(days=2)
        self.ws.save()
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get('/'), 'انتهى اشتراك الورشة')


@override_settings(MEDIA_ROOT='/tmp/bananauto-test-media')
class WorkshopSettingsTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.ws2, self.owner2, _, _ = make_shop('B')

    def post(self, **kw):
        data = {'name': 'ورشة النور', 'phone': '5551', 'address': 'الدوحة', 'tax_number': 'TRN1', 'invoice_footer': 'شكراً',
                'currency': 'SAR', 'timezone': 'Asia/Riyadh', 'phone_country_code': '966',
                'service_interval_km': 7000, 'service_interval_months': 4}
        data.update(kw)
        return self.client.post(reverse('workshop_settings'), data)

    def test_owner_updates_only_own_workshop(self):
        self.client.login(username='u_A', password='pass123')
        self.post(logo=SimpleUploadedFile('l.png', png(), content_type='image/png'))
        self.ws.refresh_from_db(); self.ws2.refresh_from_db()
        self.assertEqual((self.ws.currency, self.ws.service_interval_km, self.ws.name), ('SAR', 7000, 'ورشة النور'))
        self.assertTrue(self.ws.logo)
        self.assertNotEqual(self.ws2.name, 'ورشة النور')

    def test_non_owner_forbidden(self):
        User.objects.create_user('adv', password='pass123', workshop=self.ws, role='advisor')
        self.client.login(username='adv', password='pass123')
        self.assertEqual(self.client.get(reverse('workshop_settings')).status_code, 403)
        self.assertEqual(self.post().status_code, 403)

    def test_logo_and_identity_reach_customer_pages_and_invoice(self):
        self.client.login(username='u_A', password='pass123')
        self.post(logo=SimpleUploadedFile('l.png', png(), content_type='image/png'))
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x')
        WorkOrderItem.objects.create(order=o, description='a', quantity=1, unit_price=10)
        WorkOrder.objects.filter(pk=o.pk).update(status='approved')
        self.client.post(reverse('invoices:create', args=[o.pk]))
        inv = Invoice.objects.get()
        page = self.client.get(reverse('invoices:detail', args=[inv.pk]))
        self.assertContains(page, 'TRN1')
        self.assertContains(page, 'شكراً')
        self.assertContains(page, 'workshops/logos')
        self.client.logout()
        self.assertContains(self.client.get(f'/t/{o.token}/'), 'class="wlogo"')
        self.assertContains(self.client.get(f'/v/{self.v.token}/'), 'class="wlogo"')

    def test_timezone_is_per_workshop(self):
        self.ws.timezone = 'Asia/Tokyo'
        self.ws.save()
        self.client.login(username='u_A', password='pass123')
        r = self.client.get('/')
        self.assertEqual(timezone.get_current_timezone_name(), 'Asia/Tokyo')


class IsolationSweep(TestCase):
    """Every tenant object endpoint must 404 for another workshop's ids."""
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.ws2, self.owner2, self.c2, self.v2 = make_shop('B')
        self.o2 = WorkOrder.objects.create(workshop=self.ws2, customer=self.c2, vehicle=self.v2, complaint='x')
        WorkOrderItem.objects.create(order=self.o2, description='a', quantity=1, unit_price=5)
        self.inv2 = Invoice.objects.create(workshop=self.ws2, order=self.o2)
        self.part2 = Part.objects.create(workshop=self.ws2, name='p', quantity=1)
        self.move2 = StockMovement.objects.create(part=self.part2, delta=1, balance_after=1, reason='opening')
        self.bay2 = Bay.objects.create(workshop=self.ws2, name='b')
        self.book2 = BookingRequest.objects.create(workshop=self.ws2, vehicle=self.v2, preferred_date=timezone.localdate())
        self.c2.phone = '9990001'
        self.c2.save()
        self.client.login(username='u_A', password='pass123')

    def test_get_endpoints_404(self):
        for name, args in [('orders:detail', [self.o2.pk]), ('customers:detail', [self.c2.pk]),
                           ('customers:sticker', [self.v2.pk]), ('invoices:detail', [self.inv2.pk]),
                           ('inventory:edit', [self.part2.pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 404, name)

    def test_post_endpoints_404(self):
        for name, args in [('orders:diagnose', [self.o2.pk]), ('orders:explain', [self.o2.pk]), ('orders:item_add', [self.o2.pk]),
                           ('orders:photo_add', [self.o2.pk]), ('orders:set_status', [self.o2.pk]), ('orders:save_zones', [self.o2.pk]),
                           ('orders:estimate', [self.o2.pk]), ('customers:vehicle_create', [self.c2.pk]),
                           ('invoices:create', [self.o2.pk]), ('invoices:pay', [self.inv2.pk]),
                           ('inventory:movement_reverse', [self.move2.pk]), ('orders:bay_delete', [self.bay2.pk]),
                           ('customers:booking_done', [self.book2.pk])]:
            self.assertEqual(self.client.post(reverse(name, args=args), {}).status_code, 404, name)
        self.o2.refresh_from_db()
        self.assertEqual(self.o2.status, 'received')

    def test_lists_never_leak(self):
        self.assertNotContains(self.client.get(reverse('customers:list')), self.c2.phone)
        self.assertNotContains(self.client.get(reverse('inventory:list')), 'p</b>')
        self.assertEqual(len(self.client.get(reverse('orders:list')).context['orders']), 0)
        self.assertEqual(len(self.client.get(reverse('invoices:list')).context['invoices']), 0)


class PlateStyleTests(TestCase):
    def setUp(self):
        from apps.core.models import PlateStyle
        self.PlateStyle = PlateStyle
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.root = User.objects.create_superuser('root', password='pass123')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x')

    def test_seeded_styles_and_default_private_look(self):
        codes = set(self.PlateStyle.objects.values_list('code', flat=True))
        self.assertTrue({'private', 'taxi', 'police', 'export'} <= codes)
        self.assertEqual(set(self.PlateStyle.objects.filter(verified=True).values_list('code', flat=True)),
                         {'private', 'taxi', 'police', 'export', 'bus', 'truck', 'limousine', 'army', 'diplomatic'})
        self.assertFalse(self.PlateStyle.objects.get(code='government').is_active)
        self.client.login(username='u_A', password='pass123')
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertContains(page, 'L-single')       # vehicle without a type uses the private look
        self.assertContains(page, 'class="band zz"')

    def test_each_layout_renders(self):
        self.client.login(username='u_A', password='pass123')
        for code, marker in [('export', 'class="p-side"'), ('police', 'class="p-ft"'), ('taxi', 'QATAR TAXI'), ('limousine', 'LIMO.'), ('bus', 'class="vt"'), ('truck', 'L-block'), ('army', 'QAF'), ('diplomatic', 'class="dc"')]:
            self.v.plate_style = self.PlateStyle.objects.get(code=code)
            self.v.save()
            self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), marker)

    def test_console_edit_changes_rendering_everywhere(self):
        st = self.PlateStyle.objects.get(code='private')
        self.client.login(username='root', password='pass123')
        r = self.client.post(reverse('platform:plate_edit', args=[st.pk]), {
            'code': 'private', 'name_ar': 'خصوصي', 'layout': 'single', 'bg_color': '#ffffff', 'text_color': '#111111',
            'border_color': '#1b1d22', 'show_band': 'on', 'band_color': '#00aa00', 'band_text': 'QATAR', 'label_ar': 'قطر',
            'label_en': '', 'side_ar': '', 'side_en': '', 'is_active': 'on', 'verified': 'on'})
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), '--pband:#00aa00')

    def test_console_is_platform_only_and_preview_works(self):
        self.client.login(username='u_A', password='pass123')
        for name in ('platform:plates', 'platform:plate_new'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertEqual(self.client.post(reverse('platform:plate_preview'), {}).status_code, 403)
        self.client.login(username='root', password='pass123')
        self.assertContains(self.client.get(reverse('platform:plates')), 'أجرة')
        r = self.client.post(reverse('platform:plate_preview'), {'layout': 'stacked', 'bg_color': '#3a90d4', 'text_color': '#ffffff',
                                                                'border_color': '#ffffff', 'label_ar': 'قطر', 'side_ar': 'شرطة'})
        self.assertContains(r, 'L-stacked')

    def test_inactive_style_hidden_from_tenants_and_toggle(self):
        self.client.login(username='root', password='pass123')
        lim = self.PlateStyle.objects.get(code='government')
        self.client.post(reverse('platform:plate_toggle', args=[lim.pk]))
        lim.refresh_from_db()
        self.assertTrue(lim.is_active)
        self.client.login(username='u_A', password='pass123')
        r = self.client.get(reverse('orders:quick'))
        self.assertContains(r, 'حكومي')
        self.client.login(username='root', password='pass123')
        self.client.post(reverse('platform:plate_toggle', args=[lim.pk]))
        self.client.login(username='u_A', password='pass123')
        self.assertNotContains(self.client.get(reverse('orders:quick')), 'حكومي')

    def test_quick_reception_sets_style(self):
        self.client.login(username='u_A', password='pass123')
        taxi = self.PlateStyle.objects.get(code='taxi')
        self.client.post(reverse('orders:quick'), {'plate': '925', 'plate_style': taxi.pk, 'customer_name': 'x',
                                                   'customer_phone': '1', 'complaint': 'a'})
        from apps.customers.models import Vehicle
        self.assertEqual(Vehicle.objects.get(plate='925').plate_style, taxi)


class WesternDigitsTests(TestCase):
    def test_converts_raw_and_json_escaped_digits_only(self):
        from apps.core.digits import western_digits
        self.assertEqual(western_digits('صيانة ١٠٬٠٠٠ كم، ۵٫۵٪'), 'صيانة 10,000 كم، 5.5%')
        self.assertEqual(western_digits(r'"\u0661\u06f2 \u0627"'), r'"12 \u0627"')

    def test_pages_show_typed_arabic_digits_as_western(self):
        ws, owner, c, v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='صوت عند ٨٠ كم')
        page = self.client.get(reverse('orders:detail', args=[o.pk]))
        self.assertContains(page, 'صوت عند 80 كم')
        self.assertNotContains(page, '٨٠')


class PlateFilterTests(TestCase):
    def test_filters(self):
        from apps.core.templatetags.plates import serial_parts, words
        self.assertEqual(serial_parts('12-034'), ['12', '034'])
        self.assertEqual(serial_parts('12 034'), ['12', '034'])
        self.assertEqual(serial_parts('12034'), ['12034'])
        self.assertEqual(words('هيئة سياسية'), ['هيئة', 'سياسية'])

    def test_army_shows_western_digits_only_and_diplomatic_splits_serial(self):
        from apps.core.models import PlateStyle
        ws, owner, c, v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x')
        v.plate, v.plate_style = '12045', PlateStyle.objects.get(code='army')
        v.save()
        page = self.client.get(reverse('orders:detail', args=[o.pk]))
        self.assertContains(page, '12045')
        self.assertNotContains(page, '١٢٠٤٥')
        self.assertContains(page, 'القوات المسلحة القطرية')
        v.plate, v.plate_style = '12-034', PlateStyle.objects.get(code='diplomatic')
        v.save()
        page = self.client.get(reverse('orders:detail', args=[o.pk]))
        self.assertContains(page, '<i>12</i><u></u><i>034</i>')


class MoneyAndSearchTests(TestCase):
    def test_money_filter(self):
        from decimal import Decimal
        from apps.core.templatetags.money import money
        self.assertEqual(money(1000), '1,000')
        self.assertEqual(money(Decimal('1250.5')), '1,250.50')
        self.assertEqual(money(Decimal('100.00')), '100')
        self.assertEqual(money(0), '0')
        self.assertEqual(money(Decimal('-2500')), '-2,500')
        self.assertEqual(money(1234567.891), '1,234,567.89')
        self.assertEqual(money(None), '')

    def test_amounts_render_with_separators_on_pages(self):
        ws, owner, c, v = make_shop('A')
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x')
        WorkOrderItem.objects.create(order=o, description='محرك', quantity=1, unit_price=12500)
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get(reverse('orders:detail', args=[o.pk])), '12,500')
        WorkOrder.objects.filter(pk=o.pk).update(status='approved')
        self.client.post(reverse('invoices:create', args=[o.pk]))
        inv = Invoice.objects.get()
        self.assertContains(self.client.get(reverse('invoices:detail', args=[inv.pk])), '12,500')
        self.assertContains(self.client.get(f'/t/{o.token}/'), '12,500')

    def test_search_scoped_and_role_aware(self):
        ws, owner, c, v = make_shop('A')
        ws2, owner2, c2, v2 = make_shop('B')
        c2.name = 'عميل سري'
        c2.save()
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x')
        WorkOrder.objects.create(workshop=ws2, customer=c2, vehicle=v2, complaint='y')
        self.client.login(username='u_A', password='pass123')
        j = self.client.get(reverse('search'), {'q': v.plate}).json()
        labels = [g['label'] for g in j['groups']]
        self.assertIn('أوامر الشغل', labels)
        self.assertIn('العملاء', labels)
        self.assertEqual(self.client.get(reverse('search'), {'q': 'سري'}).json()['groups'], [])   # other workshop's data never shows
        self.assertEqual(self.client.get(reverse('search'), {'q': str(o.number)}).json()['groups'][0]['items'][0]['url'], reverse('orders:detail', args=[o.pk]))
        self.assertEqual(self.client.get(reverse('search')).json(), {'groups': []})
        tech = User.objects.create_user('tech', password='pass123', workshop=ws, role='technician')
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.client.get(reverse('search'), {'q': c.name}).json()['groups'], [])   # nothing is assigned to them
        OrderTechnician.objects.create(order=o, user=tech)
        j = self.client.get(reverse('search'), {'q': c.name}).json()
        self.assertEqual([g['label'] for g in j['groups']], ['أوامر الشغل'])   # technicians do not get customer records
        self.client.logout()
        self.assertEqual(self.client.get(reverse('search'), {'q': 'x'}).status_code, 302)

    def test_rail_has_no_section_labels_and_no_dark_mode(self):
        ws, owner, c, v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        page = self.client.get('/').content.decode()
        self.assertIn('data-side-toggle', page)
        self.assertNotIn('nav-label', page)
        self.assertNotIn('toggleTheme', page)
        self.assertIn('id="palette"', page)


class PlateNameLanguageTests(TestCase):
    """The built-in plate kinds follow the interface language, and the private plate is not listed twice."""

    def test_names_follow_the_interface_language(self):
        from django.utils import translation
        from apps.core.models import PlateStyle
        taxi = PlateStyle.objects.get(code='taxi')
        with translation.override('en'):
            self.assertEqual(str(taxi), 'Taxi')
        with translation.override('ar'):
            self.assertEqual(str(taxi), 'أجرة (تاكسي)')

    def test_vehicle_form_lists_private_once(self):
        from django.utils import translation
        from apps.customers.forms import VehicleForm
        with translation.override('en'):
            labels = [str(l) for _v, l in VehicleForm().fields['plate_style'].choices]
        self.assertEqual(labels[0], 'Private (default)')
        self.assertNotIn('Private', labels[1:])
        self.assertNotIn('خصوصي', labels)
        self.assertIn('Taxi', labels)


class StickerLinkTests(TestCase):
    def test_sticker_has_a_tap_link_that_is_not_printed(self):
        from apps.workorders.tests import make_shop
        ws, owner, c, v = make_shop('S')
        self.client.login(username=owner.username, password='pass123')
        r = self.client.get(reverse('customers:sticker', args=[v.pk]))
        self.assertContains(r, 'href="http://testserver/v/%s/"' % v.token)
        self.assertContains(r, 'class="noprint" style="margin:10px 0 0"')


class StaticFingerprintTests(TestCase):
    def test_static_links_change_with_the_file_content(self):
        import hashlib

        from django.contrib.staticfiles import finders
        from django.templatetags.static import static
        with open(finders.find('css/app.css'), 'rb') as fh:
            mark = hashlib.md5(fh.read()).hexdigest()[:10]
        self.assertEqual(static('css/app.css'), f'/static/css/app.css?v={mark}')
        self.assertContains(self.client.get(reverse('login')), f'/static/css/app.css?v={mark}')
        self.assertEqual(static('missing.css'), '/static/missing.css')


class NoBrowserDialogsTests(TestCase):
    """House rule: no browser pop-ups anywhere; confirmations and field errors go through static/js/modal.js."""

    def test_no_template_or_script_opens_a_browser_dialog(self):
        import re

        from django.conf import settings
        call = re.compile(r'(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\s*\(|onbeforeunload|[\'"]beforeunload|reportValidity|setCustomValidity')
        found = []
        for folder, patterns in (('templates', ('*.html', '*.js')), ('static/js', ('*.js',)), ('apps', ('*.py',))):
            for pattern in patterns:
                for path in (settings.BASE_DIR / folder).rglob(pattern):
                    if path.name == 'modal.js' or path.name.startswith('test'):
                        continue
                    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                        if call.search(line):
                            found.append(f'{path.relative_to(settings.BASE_DIR)}:{number}')
        self.assertEqual(found, [])

    def test_every_layout_with_forms_loads_the_dialog(self):
        from django.conf import settings
        for name in ('base.html', 'base_public.html', 'auth/base.html'):
            self.assertIn('_scripts.html', (settings.BASE_DIR / 'templates' / name).read_text(encoding='utf-8'))
        self.assertContains(self.client.get(reverse('login')), 'js/modal.js')
