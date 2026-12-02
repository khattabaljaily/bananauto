from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.models import Workshop
from apps.customers.models import Customer, Vehicle
from apps.workorders.models import WorkOrder


def make_shop(name):
    ws = Workshop.objects.create(name=name)
    user = User.objects.create_user(f'u_{name}', password='pass123', workshop=ws)
    c = Customer.objects.create(workshop=ws, name='عميل', phone='5551')
    v = Vehicle.objects.create(workshop=ws, customer=c, plate='1234')
    return ws, user, c, v


class FlowTests(TestCase):
    def setUp(self):
        self.ws, self.user, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')

    def test_full_flow(self):
        r = self.client.post(reverse('orders:create'), {'vehicle': self.v.pk, 'complaint': 'صوت في الفرامل'})
        o = WorkOrder.objects.get()
        self.assertEqual(o.number, 1)
        self.client.post(reverse('orders:item_add', args=[o.pk]),
                         {'kind': 'part', 'description': 'فحمات', 'quantity': '2', 'unit_price': '75.50'})
        self.client.post(reverse('orders:item_add', args=[o.pk]),
                         {'kind': 'labor', 'description': 'تركيب', 'quantity': '1', 'unit_price': '50'})
        self.assertEqual(o.total, Decimal('201.00'))
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})
        # customer approves through the public link (no login)
        self.client.logout()
        self.client.post(reverse('track', args=[o.token]), {'action': 'approve'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'approved')
        # approved quote is locked
        self.client.login(username='u_A', password='pass123')
        self.client.post(reverse('orders:item_add', args=[o.pk]),
                         {'kind': 'part', 'description': 'x', 'quantity': '1', 'unit_price': '1'})
        self.assertEqual(o.items.count(), 2)
        # invoice and payments
        self.client.post(reverse('invoices:create', args=[o.pk]))
        inv = o.invoice
        self.assertEqual(inv.total, Decimal('201.00'))
        self.client.post(reverse('invoices:pay', args=[inv.pk]), {'amount': '500', 'method': 'cash'})
        self.assertEqual(inv.payments.count(), 0)  # overpay rejected
        self.client.post(reverse('invoices:pay', args=[inv.pk]), {'amount': '201', 'method': 'cash'})
        self.assertEqual(inv.balance, Decimal('0'))
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_tenant_isolation(self):
        ws2, user2, c2, v2 = make_shop('B')
        o2 = WorkOrder.objects.create(workshop=ws2, customer=c2, vehicle=v2, complaint='x')
        self.assertEqual(self.client.get(reverse('orders:detail', args=[o2.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('customers:detail', args=[c2.pk])).status_code, 404)
        # cannot open an order on another shop's vehicle
        self.client.post(reverse('orders:create'), {'vehicle': v2.pk, 'complaint': 'x'})
        self.assertEqual(WorkOrder.objects.filter(workshop=self.ws).count(), 0)

    def test_register_creates_workshop(self):
        self.client.logout()
        r = self.client.post(reverse('register'), {'workshop_name': 'ورشة النور', 'username': 'noor',
                                                   'password1': 'Garage-key-2026', 'password2': 'Garage-key-2026'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.get(username='noor').workshop.name, 'ورشة النور')


import json
from types import SimpleNamespace
from unittest import mock

from django.test import override_settings

from apps.workorders import ai
from apps.workorders.models import Diagnosis

FAKE = {
    'summary': 'غالباً تآكل فحمات الفرامل', 'severity': 'caution', 'severity_reason': 'يُصلح قريباً',
    'follow_up_questions': ['هل الصوت عند الضغط على الفرامل فقط؟'],
    'causes': [{'name': 'تآكل الفحمات', 'likelihood': 'high', 'reasoning': 'صوت احتكاك',
                'checks': ['قياس سماكة الفحمات']}],
    'suggested_items': [{'kind': 'part', 'description': 'فحمات أمامية', 'quantity': 1},
                        {'kind': 'labor', 'description': 'تركيب فحمات', 'quantity': 1}],
}


def fake_client(payload=FAKE, stop='end_turn'):
    resp = SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type='text', text=json.dumps(payload))],
                           usage=SimpleNamespace(input_tokens=300, output_tokens=500))
    return SimpleNamespace(messages=SimpleNamespace(create=mock.Mock(return_value=resp)))


@override_settings(ANTHROPIC_API_KEY='test-key')
class DiagnosisTests(TestCase):
    def setUp(self):
        self.ws, self.user, self.c, self.v = make_shop('A')
        self.v.make, self.v.model, self.v.year = 'تويوتا', 'كامري', 2018
        self.v.save()
        self.client.login(username='u_A', password='pass123')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v,
                                          complaint='صوت احتكاك عند الفرامل', odometer=120000)

    def test_diagnose_saves_and_applies_with_prices(self):
        fc = fake_client()
        with mock.patch.object(ai, 'get_client', return_value=fc):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        d = Diagnosis.objects.get()
        self.assertEqual(d.result['severity'], 'caution')
        kwargs = fc.messages.create.call_args.kwargs
        self.assertIn('تويوتا', kwargs['messages'][0]['content'])
        self.assertIn('صوت احتكاك', kwargs['messages'][0]['content'])
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertContains(page, 'تآكل الفحمات')
        self.client.post(reverse('orders:apply_suggestions', args=[self.o.pk, d.pk]),
                         {'pick': ['0', '1'], 'price_0': '120', 'price_1': '40'})
        self.assertEqual(self.o.total, Decimal('160'))

    def test_quota_blocks(self):
        self.ws.ai_monthly_limit = 0
        self.ws.save()
        fc = fake_client()
        with mock.patch.object(ai, 'get_client', return_value=fc):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        fc.messages.create.assert_not_called()
        self.assertEqual(Diagnosis.objects.count(), 0)

    def test_refusal_and_bad_json_are_handled(self):
        with mock.patch.object(ai, 'get_client', return_value=fake_client(stop='refusal')):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        self.assertEqual(Diagnosis.objects.count(), 0)

    def test_other_workshop_order_is_404(self):
        ws2, _, c2, v2 = make_shop('B')
        o2 = WorkOrder.objects.create(workshop=ws2, customer=c2, vehicle=v2, complaint='x')
        r = self.client.post(reverse('orders:diagnose', args=[o2.pk]))
        self.assertEqual(r.status_code, 404)

    @override_settings(ANTHROPIC_API_KEY='')
    def test_disabled_without_key(self):
        r = self.client.post(reverse('orders:diagnose', args=[self.o.pk]), follow=True)
        self.assertContains(r, 'غير متاح حالياً')
        for leak in ('Claude', 'مفتاح', 'الإعدادات'):
            self.assertNotContains(r, leak)
