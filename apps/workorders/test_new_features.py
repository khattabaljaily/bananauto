"""Inspection, signature, insurance claim, valet and the public workshop page."""
import base64
import io
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.core.models import PublicService
from apps.customers.models import BookingRequest, Customer, Vehicle
from apps.roadside.models import ValetRequest
from apps.workorders.models import InsuranceClaim, Inspection, ServiceRating, Signature, WorkOrder
from apps.workorders.tests import make_shop
from apps.workorders.models import OrderTechnician


def team(order):
    return list(order.assignments.values_list('user_id', flat=True))


def png_data_url():
    b = io.BytesIO()
    Image.new('RGB', (40, 20), 'white').save(b, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(b.getvalue()).decode()


class InspectionSignatureClaimTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='صوت')

    def test_inspection_saved_and_shown_to_customer(self):
        r = self.client.post(reverse('orders:inspect', args=[self.o.pk, 'in']),
                             {'p_engine_oil': 'ok', 'p_brake_pads': 'bad', 'p_battery': 'warn', 'p_bogus': 'bad', 'fuel': '50', 'notes': 'خدش', 'public': '1'})
        self.assertRedirects(r, reverse('orders:detail', args=[self.o.pk]))
        i = Inspection.objects.get()
        self.assertEqual(i.results, {'engine_oil': 'ok', 'brake_pads': 'bad', 'battery': 'warn'})
        self.assertEqual(self.client.get(reverse('orders:inspect', args=[self.o.pk, 'in'])).status_code, 200)
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'تيل الفرامل')
        self.client.logout()
        self.assertContains(self.client.get(f'/t/{self.o.token}/'), 'تيل الفرامل')
        i.public = False
        i.save()
        self.assertNotContains(self.client.get(f'/t/{self.o.token}/'), 'تيل الفرامل')

    def test_bad_stage_404_and_other_workshop_isolated(self):
        self.assertEqual(self.client.get(reverse('orders:inspect', args=[self.o.pk, 'xx'])).status_code, 404)
        ws2, _, _, _ = make_shop('B')
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.get(reverse('orders:inspect', args=[self.o.pk, 'in'])).status_code, 404)

    def test_signature_png_only(self):
        url = reverse('orders:sign', args=[self.o.pk, 'in'])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {'image': 'data:image/png;base64,AAAA'})
        self.assertEqual(Signature.objects.count(), 0)
        self.client.post(url, {'image': png_data_url(), 'signer_name': 'علي'})
        s = Signature.objects.get()
        self.assertEqual(s.signer_name, 'علي')
        self.client.post(url, {'image': png_data_url()})     # replaces, never duplicates
        self.assertEqual(Signature.objects.count(), 1)
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'إقرار الاستلام')
        self.client.post(reverse('orders:sign_delete', args=[self.o.pk, 'in']))
        self.assertEqual(Signature.objects.count(), 0)

    def test_claim_flow_public_link(self):
        r = self.client.post(reverse('orders:claim_new', args=[self.o.pk]), {'insurer': 'الدرع', 'status': 'draft', 'incident_note': 'اصطدام'})
        c = InsuranceClaim.objects.get()
        self.assertRedirects(r, reverse('orders:claim', args=[c.pk]))
        self.assertEqual(c.number, 1)
        self.assertEqual(self.client.get(reverse('orders:claims')).status_code, 200)
        self.assertContains(self.client.get(reverse('orders:claim_print', args=[c.pk])), 'الدرع')
        self.client.post(reverse('orders:claim', args=[c.pk]), {'insurer': 'الدرع', 'status': 'approved', 'approved_amount': '500'})
        c.refresh_from_db()
        self.assertEqual((c.status, c.approved_amount), ('approved', Decimal('500')))
        self.client.logout()
        pub = self.client.get(f'/c/{c.token}/')
        self.assertContains(pub, 'الدرع')
        self.assertNotContains(pub, self.c.phone)
        self.assertEqual(self.client.get('/c/nope/').status_code, 404)


class ValetTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.ws.valet_enabled, self.ws.valet_fee = True, Decimal('25')
        self.ws.save()
        self.url = f'/v/{self.v.token}/valet/'

    def _post(self, **kw):
        d = {'kind': 'pickup', 'address': 'الدوحة', 'preferred_at': (timezone.localtime() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')}
        d.update(kw)
        return self.client.post(self.url, d)

    def test_fee_shown_and_copied_then_charged_exactly(self):
        self.assertContains(self.client.get(self.url), '25')
        self.assertContains(self.client.get(f'/v/{self.v.token}/'), '25')
        r = self._post()
        req = ValetRequest.objects.get()
        self.assertRedirects(r, f'/v/{self.v.token}/valet/{req.token}/')
        self.assertEqual(req.fee, Decimal('25'))
        self.ws.valet_fee = Decimal('99')          # a later price change must not touch a request already made
        self.ws.save()
        self.client.login(username='u_A', password='pass123')
        r = self.client.post(reverse('roadside:valet_to_order', args=[req.pk]))
        o = WorkOrder.objects.get()
        self.assertEqual([(i.unit_price, i.approval) for i in o.items.all()], [(Decimal('25'), 'approved')])
        self.assertEqual(o.total, Decimal('25'))
        self.assertEqual(self.client.post(reverse('roadside:valet_to_order', args=[req.pk])).status_code, 302)
        self.assertEqual(o.items.count(), 1)      # twice does not double-charge

    def test_free_service_adds_no_line(self):
        self.ws.valet_fee = Decimal('0')
        self.ws.save()
        self._post()
        self.client.login(username='u_A', password='pass123')
        self.client.post(reverse('roadside:valet_to_order', args=[ValetRequest.objects.get().pk]))
        self.assertEqual(WorkOrder.objects.get().items.count(), 0)

    def test_disabled_past_time_and_limits(self):
        self._post(preferred_at='2020-01-01T10:00')
        self.assertEqual(ValetRequest.objects.count(), 0)
        self._post(), self._post(), self._post()
        self.assertEqual(ValetRequest.objects.count(), 2)
        self.ws.valet_enabled = False
        self.ws.save()
        self.assertContains(self.client.get(self.url), 'غير متاحة')

    def test_staff_status_queues_message_and_cancel(self):
        self._post()
        req = ValetRequest.objects.get()
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.get(reverse('roadside:valet_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('roadside:valet_detail', args=[req.pk])).status_code, 200)
        self.client.post(reverse('roadside:valet_update', args=[req.pk]), {'status': 'on_way'})   # needs a driver
        req.refresh_from_db()
        self.assertEqual(req.status, 'new')
        self.client.post(reverse('roadside:valet_update', args=[req.pk]), {'status': 'on_way', 'driver_name': 'سعيد'})
        req.refresh_from_db()
        self.assertEqual(req.status, 'on_way')
        from apps.core.models import Notification
        self.assertTrue(Notification.objects.filter(kind='valet:on_way').exists())

    def test_other_workshop_cannot_open(self):
        self._post()
        make_shop('B')
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.get(reverse('roadside:valet_detail', args=[ValetRequest.objects.get().pk])).status_code, 404)


class PublicPageTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')

    def _enable(self):
        self.client.login(username='u_A', password='pass123')
        return self.client.post(reverse('public_settings'), {'public_enabled': 'on', 'slug': 'alpha-auto', 'public_about': 'ورشة', 'show_reviews': 'on', 'valet_fee': '0'})

    def test_off_by_default_then_enabled(self):
        self.ws.slug = 'alpha-auto'
        self.ws.save()
        self.assertEqual(self.client.get('/w/alpha-auto/').status_code, 404)
        self._enable()
        self.client.logout()
        self.assertEqual(self.client.get('/w/alpha-auto/').status_code, 200)

    def test_slug_rules(self):
        self.client.login(username='u_A', password='pass123')
        r = self.client.post(reverse('public_settings'), {'public_enabled': 'on', 'slug': 'admin', 'valet_fee': '0'})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse('public_settings'), {'public_enabled': 'on', 'valet_fee': '0'})   # enabled without a slug
        self.assertEqual(r.status_code, 200)
        make_shop('B')
        self.ws.refresh_from_db()
        self.assertFalse(self.ws.public_enabled)

    def test_services_and_reviews(self):
        self._enable()
        self.client.post(reverse('public_service_add'), {'name': 'تغيير زيت', 'price_text': 'من 80'})
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x', status='delivered')
        ServiceRating.objects.create(workshop=self.ws, order=o, stars=5, comment='ممتازة')
        self.client.logout()
        page = self.client.get('/w/alpha-auto/')
        self.assertContains(page, 'تغيير زيت')
        self.assertContains(page, 'ممتازة')
        self.ws.refresh_from_db()
        self.ws.show_reviews = False
        self.ws.save()
        self.assertNotContains(self.client.get('/w/alpha-auto/'), 'ممتازة')

    def test_booking_creates_request_and_is_rate_limited(self):
        self._enable()
        self.client.logout()
        d = {'name': 'خالد', 'phone': '55512345', 'plate': 'ab 123', 'preferred_date': (timezone.localdate() + timedelta(days=2)).isoformat()}
        r = self.client.post('/w/alpha-auto/', d)
        self.assertEqual(r.status_code, 302)
        b = BookingRequest.objects.get()
        self.assertEqual(b.vehicle.plate, 'AB123')
        self.assertEqual(b.vehicle.customer.name, 'خالد')
        self.client.post('/w/alpha-auto/', dict(d, website='spam'))     # honeypot
        self.assertEqual(BookingRequest.objects.count(), 1)
        self.client.post('/w/alpha-auto/', dict(d, preferred_date='2020-01-01'))
        self.assertEqual(BookingRequest.objects.count(), 1)
        for _ in range(6):
            self.client.post('/w/alpha-auto/', d)
        self.assertEqual(BookingRequest.objects.count(), 5)


class EnglishInterfaceTests(TestCase):
    """The new screens must not leak Arabic into the English interface."""
    def leaks(self, html):
        import re
        html = re.sub(r'<(script|style)\b.*?</\1>', '', html, flags=re.S)
        html = re.sub(r'<svg\b.*?</svg>', '', html, flags=re.S)
        html = re.sub(r'<form class="langsw".*?</form>', '', html, flags=re.S)
        html = re.sub(r'<a class="cust-lang".*?</a>', '', html, flags=re.S)   # the customer pages' switch names Arabic in Arabic
        html = html.replace('قطر', '').replace('قطـر', '')
        return re.findall(r'[^<>\n]{0,25}[؀-ۿ]+[^<>\n]{0,25}', html)

    def test_new_pages_in_english(self):
        ws, owner, c, v = make_shop('A')
        c.name, c.language = 'Sam', 'en'   # the customer pages follow the customer's language
        c.save()
        ws.valet_enabled, ws.valet_fee, ws.slug, ws.public_enabled = True, Decimal('10'), 'en-shop', True
        ws.save()
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x')
        Inspection.objects.create(order=o, stage='in', results={'battery': 'warn', 'engine_oil': 'ok', 'brake_pads': 'bad'}, fuel='50')
        sg = Signature(order=o, stage='in', signer_name='Sam')
        sg.image.save('s.png', __import__('django.core.files.base', fromlist=['ContentFile']).ContentFile(base64.b64decode(png_data_url().split(',')[1])))
        claim = InsuranceClaim.objects.create(workshop=ws, order=o, insurer='Ins')
        req = ValetRequest.objects.create(workshop=ws, vehicle=v, address='x', preferred_at=timezone.now() + timedelta(days=1), fee=10)
        PublicService.objects.create(workshop=ws, name='Oil', price_text='from 80')
        self.client.login(username='u_A', password='pass123')
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        urls = [reverse('orders:inspect', args=[o.pk, 'in']), reverse('orders:sign', args=[o.pk, 'out']), reverse('orders:detail', args=[o.pk]),
                reverse('orders:claims'), reverse('orders:claim', args=[claim.pk]), reverse('orders:claim_print', args=[claim.pk]),
                reverse('orders:claim_new', args=[o.pk]), reverse('roadside:valet_list'), reverse('roadside:valet_detail', args=[req.pk]),
                reverse('public_settings'), reverse('workshop_settings'), reverse('dashboard'),
                reverse('payroll:technicians'), reverse('payroll:employee_new'), reverse('payroll:home'),
                f'/t/{o.token}/', f'/v/{v.token}/', f'/v/{v.token}/valet/', f'/v/{v.token}/valet/{req.token}/', '/w/en-shop/', f'/c/{claim.token}/']
        bad = []
        for u in urls:
            # the workshop's page has no customer behind it: the visitor picks English with the switch
            r = self.client.get(u + '?lang=en', follow=True) if u.startswith('/w/') else self.client.get(u)
            self.assertEqual(r.status_code, 200, u)
            bad += [(u, m) for m in self.leaks(r.content.decode())]
        self.assertEqual(bad, [], msg='\n'.join(map(str, bad)))


class EditVehicleCustomerTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')

    def test_edit_vehicle_and_customer(self):
        r = self.client.post(reverse('customers:vehicle_edit', args=[self.v.pk]), {'plate': self.v.plate, 'make': 'Toyota', 'model': 'Camry', 'year': '2020', 'color': 'x', 'vin': ''})
        self.assertRedirects(r, reverse('customers:vehicle_detail', args=[self.v.pk]))
        self.v.refresh_from_db()
        self.assertEqual((self.v.make, self.v.model), ('Toyota', 'Camry'))
        r = self.client.post(reverse('customers:customer_edit', args=[self.c.pk]), {'name': 'خالد', 'phone': self.c.phone, 'notes': ''})
        self.assertRedirects(r, reverse('customers:detail', args=[self.c.pk]))
        self.c.refresh_from_db()
        self.assertEqual(self.c.name, 'خالد')
        for u in (reverse('customers:detail', args=[self.c.pk]), reverse('customers:vehicle_detail', args=[self.v.pk])):
            self.assertContains(self.client.get(u), 'edit')

    def test_other_workshop_cannot_edit(self):
        make_shop('B')
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.get(reverse('customers:vehicle_edit', args=[self.v.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('customers:customer_edit', args=[self.c.pk]), {'name': 'x', 'phone': '1'}).status_code, 404)


class TechnicianTests(TestCase):
    def setUp(self):
        from apps.accounts.models import User
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='صوت', status='approved')
        self.client.login(username='tech', password='pass123')

    def test_take_note_status_from_mine(self):
        r = self.client.get(reverse('orders:mine'))
        self.assertContains(r, 'استلم هذا الأمر')
        self.client.post(reverse('orders:take', args=[self.o.pk]), {'next': 'mine'})
        self.assertEqual(team(self.o), [self.tech.pk])
        r = self.client.post(reverse('orders:note_add', args=[self.o.pk]), {'text': 'وجدت تسريب زيت', 'next': 'mine'})
        self.assertRedirects(r, reverse('orders:mine'))
        self.assertContains(self.client.get(reverse('orders:mine')), 'وجدت تسريب زيت')
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'وجدت تسريب زيت')
        self.assertContains(self.client.get(reverse('orders:mine')), 'ابدأ الإصلاح')
        r = self.client.post(reverse('orders:set_status', args=[self.o.pk]), {'status': 'in_progress', 'next': 'mine'})
        self.assertRedirects(r, reverse('orders:mine'))
        self.o.refresh_from_db()
        self.assertEqual(self.o.status, 'in_progress')
        self.assertContains(self.client.get(reverse('orders:mine')), 'الإصلاح مكتمل')

    def test_my_orders_belongs_to_technicians_and_the_manager_assigns(self):
        from apps.accounts.models import User
        desk = User.objects.create_user('desk', password='pass123', workshop=self.ws, role='advisor')
        for username in ('u_A', 'desk'):
            self.client.login(username=username, password='pass123')
            self.assertEqual(self.client.get(reverse('orders:mine')).status_code, 403)
            self.assertEqual(self.client.post(reverse('orders:take', args=[self.o.pk])).status_code, 403)
            self.assertNotContains(self.client.get(reverse('dashboard')), 'href="%s"' % reverse('orders:mine'))
        url = reverse('orders:assign', args=[self.o.pk])
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertEqual(list(page.context['technicians']), [self.tech])
        self.client.post(url, {'technician': self.tech.pk})
        self.assertEqual(team(self.o), [self.tech.pk])
        self.client.post(url, {'technician': desk.pk})          # only technicians can be assigned
        self.assertEqual(team(self.o), [self.tech.pk])
        self.client.post(reverse('orders:unassign', args=[self.o.pk, self.tech.pk]))
        self.assertEqual(team(self.o), [])
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.client.post(url, {'technician': self.tech.pk}).status_code, 403)

    def test_empty_note_rejected_and_take_does_not_steal(self):
        self.client.post(reverse('orders:note_add', args=[self.o.pk]), {'text': '   '})
        self.assertEqual(self.o.notes.count(), 0)
        OrderTechnician.objects.create(order=self.o, user=self.owner)
        self.client.post(reverse('orders:take', args=[self.o.pk]))
        self.assertEqual(team(self.o), [self.owner.pk])

    def test_photo_from_mine_returns_to_mine(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        OrderTechnician.objects.create(order=self.o, user=self.tech)
        b = io.BytesIO()
        Image.new('RGB', (8, 8), 'white').save(b, 'PNG')
        r = self.client.post(reverse('orders:photo_add', args=[self.o.pk]), {'image': SimpleUploadedFile('a.png', b.getvalue(), 'image/png'), 'stage': 'other', 'next': 'mine'})
        self.assertRedirects(r, reverse('orders:mine'))
        self.assertEqual(self.o.photos.count(), 1)

    def test_other_workshop_isolated(self):
        make_shop('B')
        self.client.login(username='u_B', password='pass123')
        self.assertEqual(self.client.post(reverse('orders:note_add', args=[self.o.pk]), {'text': 'x'}).status_code, 404)
        from apps.accounts.models import User
        User.objects.create_user('tech_b', password='pass123', workshop=User.objects.get(username='u_B').workshop, role='technician')
        self.client.login(username='tech_b', password='pass123')
        self.assertNotContains(self.client.get(reverse('orders:mine')), '#%d' % self.o.number + '<')


class HealthScoreTests(TestCase):
    def setUp(self):
        from django.utils import translation
        from apps.customers.health import vehicle_health
        translation.activate('ar')                     # reasons are compared as Arabic text, whatever a previous test left active
        self.addCleanup(translation.deactivate)
        self.health = vehicle_health
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x', status='delivered')

    def test_inspection_points_lower_the_score_and_are_listed(self):
        base = self.health(self.v)[0]               # delivered record, no inspection yet
        Inspection.objects.create(order=self.o, stage='out', results={'brake_pads': 'bad', 'battery': 'warn', 'engine_oil': 'ok'})
        score, label, reasons = self.health(self.v)
        self.assertEqual(score, base - 8 - 3)
        self.assertTrue(any('تيل الفرامل' in r for r in reasons))
        self.assertTrue(any('1 نقاط تحتاج متابعة' in r or '1' in r for r in reasons))

    def test_intake_findings_stop_counting_after_delivery(self):
        Inspection.objects.create(order=self.o, stage='in', results={'brake_pads': 'bad', 'tires_front': 'bad'})
        self.assertFalse(any('تيل الفرامل' in r for r in self.health(self.v)[2]))        # delivered job, no delivery check
        open_o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='y', status='in_progress')
        Inspection.objects.create(order=open_o, stage='in', results={'brake_pads': 'bad'})
        self.assertTrue(any('تيل الفرامل' in r for r in self.health(self.v)[2]))          # a job still open: it counts

    def test_caps_and_floor(self):
        Inspection.objects.create(order=self.o, stage='out', results={c: 'bad' for c in ('brake_pads', 'battery', 'belts', 'leaks', 'ac', 'seats', 'dash')})
        score, _l, reasons = self.health(self.v)
        self.assertEqual(score, 100 - 32)
        self.assertTrue(any('نقاط أخرى' in r for r in reasons))

    def test_odometer_past_service_km(self):
        self.v.next_service_km = 10000
        self.v.save()
        WorkOrder.objects.filter(pk=self.o.pk).update(odometer=10500)
        self.assertTrue(any('عدّاد' in r for r in self.health(self.v)[2]))
        self.assertEqual(self.health(self.v)[0], 75)
        self.v.next_service_date = timezone.localdate() - timedelta(days=1)       # both overdue: deducted once
        self.assertEqual(self.health(self.v)[0], 75)


class QuoteFromInspectionTests(TestCase):
    def test_a_fault_is_quoted_once_and_the_row_says_so(self):
        from apps.workorders.models import Inspection
        ws, owner, c, v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        o = WorkOrder.objects.create(workshop=ws, customer=c, vehicle=v, complaint='x')
        Inspection.objects.create(order=o, stage='in', results={'battery': 'warn', 'brake_pads': 'bad'})
        page = reverse('orders:detail', args=[o.pk])
        self.assertContains(self.client.get(page), 'name="finding"', count=2)
        data = {'finding': 'battery', 'kind': 'labor', 'quantity': '1', 'description': 'البطارية', 'unit_price': '150'}
        r = self.client.post(reverse('orders:item_add', args=[o.pk]), data)
        self.assertRedirects(r, page + '#checks', fetch_redirect_response=False)
        self.client.post(reverse('orders:item_add', args=[o.pk]), data)          # a second press adds nothing
        self.assertEqual(o.items.count(), 1)
        r = self.client.get(page)
        self.assertContains(r, 'name="finding"', count=1)
        self.assertContains(r, 'مضاف للعرض')
        self.client.post(reverse('orders:item_delete', args=[o.pk, o.items.get().pk]))
        self.assertContains(self.client.get(page), 'name="finding"', count=2)    # removed from the quote: can be added again
