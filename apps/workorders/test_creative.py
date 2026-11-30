import io
import json
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import User
from apps.customers.health import vehicle_health
from apps.customers.models import BookingRequest, Customer, Vehicle
from apps.workorders import ai
from apps.workorders.models import AiRequest, Bay, Diagnosis, WorkOrder
from apps.workorders.tests import FAKE, fake_client, make_shop
from apps.workorders.zones import clean_zones

PLATE = {'plate': '12 345', 'make': 'تويوتا', 'model': 'كامري', 'color': 'أبيض', 'confidence': 'high', 'notes': ''}


def png():
    b = io.BytesIO()
    Image.new('RGB', (4, 4), 'white').save(b, 'PNG')
    return b.getvalue()


def reply(payload):
    return fake_client(payload)


@override_settings(ANTHROPIC_API_KEY='k')
class ZonesAndQuickTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')

    def test_clean_zones(self):
        self.assertEqual(clean_zones('engine, bogus,engine,tires'), ['engine', 'tires'])
        self.assertEqual(clean_zones(['ac']), ['ac'])

    def test_zones_flow_into_prompt_and_heat_map(self):
        r = self.client.post(reverse('orders:create'), {'vehicle': self.v.pk, 'complaint': 'x', 'zones': 'engine,front_axle,zzz'})
        o = WorkOrder.objects.get()
        self.assertEqual(o.zones, ['engine', 'front_axle'])
        payload = dict(FAKE, causes=[dict(FAKE['causes'][0], zone='front_axle', likelihood='high')])
        fc = reply(payload)
        with mock.patch.object(ai, 'get_client', return_value=fc):
            self.client.post(reverse('orders:diagnose', args=[o.pk]))
        self.assertIn('المحرك', fc.messages.create.call_args.kwargs['messages'][0]['content'])
        page = self.client.get(reverse('orders:detail', args=[o.pk]))
        self.assertEqual(page.context['heat'], {'front_axle': 'high'})
        self.assertContains(page, 'data-zone="engine"')
        self.client.post(reverse('orders:save_zones', args=[o.pk]), {'zones': 'tires'})
        o.refresh_from_db()
        self.assertEqual(o.zones, ['tires'])

    def test_quick_plate_reads_and_finds_existing(self):
        self.v.plate = '12345'
        self.v.save()
        with mock.patch.object(ai, 'get_client', return_value=reply(PLATE)):
            r = self.client.post(reverse('orders:quick_plate'), {'image': SimpleUploadedFile('p.png', png(), content_type='image/png')})
        j = r.json()
        self.assertEqual(j['plate'], '12345')
        self.assertEqual(j['existing']['customer_name'], 'عميل')
        self.assertEqual(AiRequest.objects.get().kind, 'plate')

    def test_quick_plate_error_is_json(self):
        with mock.patch.object(ai, 'get_client', return_value=reply(PLATE)):
            r = self.client.post(reverse('orders:quick_plate'), {})
        self.assertEqual(r.status_code, 400)

    def test_quick_submit_new_car_creates_everything_and_diagnoses(self):
        with mock.patch.object(ai, 'get_client', return_value=reply(FAKE)):
            r = self.client.post(reverse('orders:quick'), {
                'plate': '99-888', 'make': 'نيسان', 'model': 'باترول', 'customer_name': 'سالم', 'customer_phone': '5550009',
                'complaint': 'ما يبرد', 'zones': 'ac', 'diagnose': '1'})
        o = WorkOrder.objects.get()
        self.assertRedirects(r, reverse('orders:detail', args=[o.pk]))
        self.assertEqual(o.vehicle.plate, '99888')
        self.assertEqual(o.zones, ['ac'])
        self.assertEqual(Diagnosis.objects.count(), 1)

    def test_quick_submit_existing_car_needs_no_customer(self):
        r = self.client.post(reverse('orders:quick'), {'plate': self.v.plate, 'complaint': 'صوت'})
        self.assertEqual(WorkOrder.objects.get().customer, self.c)

    def test_quick_validation(self):
        self.client.post(reverse('orders:quick'), {'plate': 'NEW1', 'complaint': 'x'})
        self.assertEqual(WorkOrder.objects.count(), 0)  # new car without customer
        self.assertEqual(Vehicle.objects.filter(plate='NEW1').count(), 0)


class PassportTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')

    def test_public_passport_and_booking(self):
        r = self.client.get(f'/v/{self.v.token}/')
        self.assertContains(r, self.v.plate)
        when = (timezone.localdate() + timedelta(days=3)).isoformat()
        self.client.post(f'/v/{self.v.token}/', {'preferred_date': when, 'note': 'زيت'})
        self.assertEqual(BookingRequest.objects.get().note, 'زيت')
        past = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.client.post(f'/v/{self.v.token}/', {'preferred_date': past})
        self.assertEqual(BookingRequest.objects.count(), 1)
        self.assertEqual(self.client.get('/v/nope/').status_code, 404)

    def test_health_score_is_explained(self):
        score, label, reasons = vehicle_health(self.v)
        self.assertEqual(score, 75)
        self.assertIn('لا يوجد سجل صيانة بعد', reasons)
        self.assertIn('لم تُفحص السيارة بعد، فالدرجة تقديرية', reasons)
        self.v.next_service_date = timezone.localdate() - timedelta(days=1)
        self.assertEqual(vehicle_health(self.v)[0], 50)
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x')
        Diagnosis.objects.create(order=o, result={'severity': 'stop_driving'})
        self.assertEqual(vehicle_health(self.v)[0], 10)

    def test_staff_pages_and_roles(self):
        tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='u_A', password='pass123')
        self.assertContains(self.client.get(reverse('customers:sticker', args=[self.v.pk])), '<svg')
        BookingRequest.objects.create(workshop=self.ws, vehicle=self.v, preferred_date=timezone.localdate())
        self.assertContains(self.client.get(reverse('customers:bookings')), self.v.plate)
        b = BookingRequest.objects.get()
        self.client.post(reverse('customers:booking_done', args=[b.pk]))
        b.refresh_from_db()
        self.assertTrue(b.handled)
        self.client.login(username='tech', password='pass123')
        for name in ('customers:bookings', 'orders:quick'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertEqual(self.client.get(reverse('customers:sticker', args=[self.v.pk])).status_code, 403)

    def test_other_workshop_sticker_404(self):
        ws2, u2, c2, v2 = make_shop('B')
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.get(reverse('customers:sticker', args=[v2.pk])).status_code, 404)


class BayTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        self.bay1 = Bay.objects.create(workshop=self.ws, name='منصة 1')
        self.bay2 = Bay.objects.create(workshop=self.ws, name='منصة 2')
        self.o1 = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='a', status='approved')
        self.o2 = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='b', status='approved')

    def assign(self, o, bay):
        return self.client.post(reverse('orders:bay_assign'), {'order': o.pk, 'bay': bay.pk if bay else ''},
                                headers={'x-requested-with': 'fetch'})

    def test_assign_starts_clock_and_one_car_per_bay(self):
        self.assertEqual(self.assign(self.o1, self.bay1).status_code, 200)
        self.o1.refresh_from_db()
        self.assertEqual((self.o1.bay, self.o1.status), (self.bay1, 'in_progress'))
        self.assertIsNotNone(self.o1.started_at)
        r = self.assign(self.o2, self.bay1)
        self.assertEqual(r.status_code, 409)
        self.o2.refresh_from_db()
        self.assertIsNone(self.o2.bay)

    def test_unassign_and_ready_frees_bay(self):
        self.assign(self.o1, self.bay1)
        self.assign(self.o1, None)
        self.o1.refresh_from_db()
        self.assertIsNone(self.o1.bay)
        self.assign(self.o1, self.bay2)
        self.client.post(reverse('orders:set_status', args=[self.o1.pk]), {'status': 'ready'})
        self.o1.refresh_from_db()
        self.assertIsNone(self.o1.bay)

    def test_board_estimate_and_tenant_isolation(self):
        self.assign(self.o1, self.bay1)
        self.client.post(reverse('orders:estimate', args=[self.o1.pk]), {'minutes': '90'})
        page = self.client.get(reverse('orders:bays'))
        self.assertContains(page, 'data-est="90"')
        ws2, u2, c2, v2 = make_shop('B')
        other = WorkOrder.objects.create(workshop=ws2, customer=c2, vehicle=v2, complaint='x', status='approved')
        self.assertEqual(self.assign(other, self.bay1).status_code, 404)

    def test_technician_views_but_cannot_manage(self):
        User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.client.login(username='tech', password='pass123')
        self.assertEqual(self.client.get(reverse('orders:bays')).status_code, 200)
        self.assertEqual(self.assign(self.o1, self.bay1).status_code, 403)
        self.assertEqual(self.client.post(reverse('orders:bay_create'), {'name': 'x'}).status_code, 403)

