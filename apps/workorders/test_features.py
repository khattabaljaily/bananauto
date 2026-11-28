import io
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.billing.models import Invoice
from apps.core.templatetags.wa import wa_url
from apps.inventory.models import Part
from apps.workorders import ai
from apps.workorders.models import AiRequest, WorkOrder, WorkOrderItem
from apps.workorders.tests import FAKE, fake_client, make_shop

OBD = {'code': 'P0301', 'meaning': 'فشل اشتعال في الأسطوانة 1', 'severity': 'caution', 'severity_reason': 'x',
       'causes': ['بوجيه'], 'checks': ['فحص البوجيه'], 'notes': ''}
PHOTO = {'observations': 'تسريب زيت', 'likely_issues': ['جوان'], 'severity': 'caution', 'severity_reason': 'x',
         'next_steps': ['فحص']}


def reply(payload):
    import json
    return fake_client(payload)


def png_bytes():
    b = io.BytesIO()
    Image.new('RGB', (4, 4), 'red').save(b, 'PNG')
    return b.getvalue()


@override_settings(ANTHROPIC_API_KEY='k', MEDIA_ROOT='/tmp/bananauto-test-media')
class FeatureTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v,
                                          complaint='صوت', odometer=50000)

    def test_wa_url(self):
        self.assertEqual(wa_url('55512345', 'مرحبا'), 'https://wa.me/97455512345?text=%D9%85%D8%B1%D8%AD%D8%A8%D8%A7')
        self.assertTrue(wa_url('+974 5551 2345', 'x').startswith('https://wa.me/97455512345'))
        self.assertTrue(wa_url('0097455512345', 'x').startswith('https://wa.me/97455512345'))

    def test_obd(self):
        with mock.patch.object(ai, 'get_client', return_value=reply(OBD)):
            r = self.client.post(reverse('orders:obd'), {'code': 'p0301'})
        self.assertContains(r, 'فشل اشتعال')
        self.assertEqual(AiRequest.objects.get().query, 'P0301')

    def test_explain_needs_diagnosis_then_works(self):
        self.client.post(reverse('orders:explain', args=[self.o.pk]))
        self.assertEqual(AiRequest.objects.count(), 0)
        with mock.patch.object(ai, 'get_client', return_value=reply(FAKE)):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        fc = fake_client()
        fc.messages.create.return_value.content[0].text = 'مرحباً، سيارتك تحتاج فحص الفرامل.'
        with mock.patch.object(ai, 'get_client', return_value=fc):
            self.client.post(reverse('orders:explain', args=[self.o.pk]))
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertContains(page, 'سيارتك تحتاج فحص الفرامل')
        self.assertContains(page, 'https://wa.me/')

    def test_photo_upload_and_analysis_sends_image_block(self):
        f = SimpleUploadedFile('a.png', png_bytes(), content_type='image/png')
        self.client.post(reverse('orders:photo_add', args=[self.o.pk]), {'image': f, 'note': 'تسريب'})
        photo = self.o.photos.get()
        fc = reply(PHOTO)
        with mock.patch.object(ai, 'get_client', return_value=fc):
            self.client.post(reverse('orders:photo_analyze', args=[self.o.pk, photo.pk]))
        content = fc.messages.create.call_args.kwargs['messages'][0]['content']
        self.assertEqual(content[0]['type'], 'image')
        self.assertEqual(content[0]['source']['media_type'], 'image/png')
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'تسريب زيت')

    def test_quota_is_shared_across_ai_kinds(self):
        self.ws.ai_monthly_limit = 1
        self.ws.save()
        fc = reply(OBD)
        with mock.patch.object(ai, 'get_client', return_value=fc):
            self.client.post(reverse('orders:obd'), {'code': 'P0301'})
            self.client.post(reverse('orders:obd'), {'code': 'P0302'})
        self.assertEqual(AiRequest.objects.count(), 1)

    def test_stock_deducts_once_on_delivery_and_sets_reminder(self):
        part = Part.objects.create(workshop=self.ws, name='فلتر', quantity=10, cost=8, price=20)
        self.client.post(reverse('orders:item_add', args=[self.o.pk]), {'kind': 'labor', 'part': part.pk, 'quantity': '2'})
        item = self.o.items.get()
        self.assertEqual((item.unit_price, item.unit_cost, item.description), (Decimal('20'), Decimal('8'), 'فلتر'))
        for _ in range(2):
            self.client.post(reverse('orders:set_status', args=[self.o.pk]), {'status': 'delivered'})
        part.refresh_from_db(); self.v.refresh_from_db()
        self.assertEqual(part.quantity, Decimal('8'))
        self.assertEqual(self.v.next_service_km, 55000)
        self.assertIsNotNone(self.v.next_service_date)
        self.assertNotContains(self.client.get(reverse('customers:reminders')), self.v.plate)  # 6 months away
        from django.utils import timezone
        self.v.next_service_date = timezone.localdate()
        self.v.save()
        self.assertContains(self.client.get(reverse('customers:reminders')), self.v.plate)

    def test_item_requires_description_and_price_without_part(self):
        self.client.post(reverse('orders:item_add', args=[self.o.pk]), {'kind': 'labor', 'quantity': '1'})
        self.assertEqual(self.o.items.count(), 0)

    def test_invoice_qr_public_verify_and_report_profit(self):
        part = Part.objects.create(workshop=self.ws, name='فلتر', quantity=10, cost=8, price=20)
        self.client.post(reverse('orders:item_add', args=[self.o.pk]), {'kind': 'part', 'part': part.pk, 'quantity': '1'})
        self.client.post(reverse('orders:item_add', args=[self.o.pk]),
                         {'kind': 'labor', 'description': 'أجور', 'quantity': '1', 'unit_price': '30'})
        self.client.post(reverse('invoices:create', args=[self.o.pk]))
        inv = Invoice.objects.get()
        page = self.client.get(reverse('invoices:detail', args=[inv.pk]))
        self.assertContains(page, '<svg')
        self.client.logout()
        self.assertContains(self.client.get(f'/i/{inv.token}/'), 'فاتورة صحيحة')
        self.client.login(username='u_A', password='pass123')
        r = self.client.get(reverse('reports:overview'))
        self.assertEqual(r.context['revenue'], Decimal('50'))
        self.assertEqual(r.context['profit'], Decimal('42'))


class RoleTests(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.adv = User.objects.create_user('adv', password='pass123', workshop=self.ws, role='advisor')

    def codes(self, username, names):
        self.client.login(username=username, password='pass123')
        return {n: self.client.get(reverse(n)).status_code for n in names}

    def test_technician_limits(self):
        r = self.codes('tech', ['dashboard', 'orders:list', 'orders:obd', 'customers:list', 'invoices:list',
                                'inventory:list', 'reports:overview', 'team'])
        self.assertEqual([r[k] for k in ('dashboard', 'orders:list', 'orders:obd')], [200, 200, 200])
        self.assertTrue(all(r[k] == 403 for k in ('customers:list', 'invoices:list', 'inventory:list',
                                                  'reports:overview', 'team')))

    def test_advisor_limits(self):
        r = self.codes('adv', ['customers:list', 'invoices:list', 'inventory:list', 'customers:reminders',
                               'reports:overview', 'team'])
        self.assertTrue(all(r[k] == 200 for k in ('customers:list', 'invoices:list', 'inventory:list', 'customers:reminders')))
        self.assertTrue(all(r[k] == 403 for k in ('reports:overview', 'team')))

    def test_owner_everything_and_team_management(self):
        r = self.codes('u_A', ['dashboard', 'customers:list', 'inventory:list', 'reports:overview', 'team',
                               'customers:reminders', 'orders:obd', 'orders:create'])
        self.assertTrue(all(v == 200 for v in r.values()), r)
        self.client.post(reverse('team_add'), {'username': 'new1', 'role': 'technician',
                                               'password1': 'secret123', 'password2': 'secret123'})
        new = User.objects.get(username='new1')
        self.assertEqual(new.workshop, self.ws)
        self.client.post(reverse('team_toggle', args=[self.owner.pk]))  # can't lock self out
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)

    def test_cannot_manage_other_workshops_team(self):
        ws2, u2, _, _ = make_shop('B')
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.post(reverse('team_toggle', args=[u2.pk])).status_code, 404)
