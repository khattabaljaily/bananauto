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
        self.client.post(reverse('orders:set_status', args=[self.o.pk]), {'status': 'approved'})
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
        self.client.post(reverse('orders:set_status', args=[self.o.pk]), {'status': 'approved'})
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
                                'inventory:list', 'reports:overview', 'payroll:home'])
        self.assertEqual([r[k] for k in ('dashboard', 'orders:list', 'orders:obd')], [200, 200, 200])
        self.assertTrue(all(r[k] == 403 for k in ('customers:list', 'invoices:list', 'inventory:list',
                                                  'reports:overview', 'payroll:home')))

    def test_advisor_limits(self):
        r = self.codes('adv', ['customers:list', 'invoices:list', 'inventory:list', 'customers:reminders',
                               'reports:overview', 'payroll:home'])
        self.assertTrue(all(r[k] == 200 for k in ('customers:list', 'invoices:list', 'inventory:list', 'customers:reminders')))
        self.assertTrue(all(r[k] == 403 for k in ('reports:overview', 'payroll:home')))

    def test_owner_everything_and_account_suspension(self):
        r = self.codes('u_A', ['dashboard', 'customers:list', 'inventory:list', 'reports:overview', 'payroll:home',
                               'payroll:technicians', 'orders:obd', 'customers:reminders', 'orders:create'])
        self.assertTrue(all(v == 200 for v in r.values()), r)
        self.client.post(reverse('payroll:account_toggle', args=[self.tech.pk]))
        self.tech.refresh_from_db()
        self.assertFalse(self.tech.is_active)
        r = self.client.post(reverse('payroll:account_toggle', args=[self.owner.pk]))  # owners are never suspended
        self.assertEqual(r.status_code, 404)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)

    def test_cannot_manage_other_workshops_accounts(self):
        ws2, u2, _, _ = make_shop('B')
        other = User.objects.create_user('other', password='pass123', workshop=ws2, role='technician')
        self.client.login(username='u_A', password='pass123')
        self.assertEqual(self.client.post(reverse('payroll:account_toggle', args=[other.pk])).status_code, 404)


GOOD = dict(FAKE, causes=[dict(c, zone='engine') for c in FAKE['causes']])   # FAKE predates the body zones; DeepSeek replies are validated


def ds_reply(payload, finish='stop', tin=100, tout=50):
    """A DeepSeek chat-completions reply carrying ``payload`` (a dict -> JSON text, or a raw string)."""
    import json
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return 200, {'choices': [{'message': {'content': text}, 'finish_reason': finish}], 'usage': {'prompt_tokens': tin, 'completion_tokens': tout}}


@override_settings(AI_TEXT_PROVIDER='deepseek', DEEPSEEK_API_KEY='ds-key', DEEPSEEK_MODEL='deepseek-chat', ANTHROPIC_API_KEY='',
                   MEDIA_ROOT='/tmp/bananauto-test-media')
class DeepSeekTests(TestCase):
    """Text features can be answered by DeepSeek; anything that reads an image needs Claude."""

    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        self.client.login(username='u_A', password='pass123')
        self.o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='صوت', odometer=50000)

    def diagnose(self, *replies):
        with mock.patch.object(ai, '_post_json', side_effect=list(replies)) as post, \
                mock.patch.object(ai, 'get_client', side_effect=AssertionError('Claude must not be called')):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        return post

    def test_diagnosis_is_answered_by_deepseek_and_recorded(self):
        from apps.workorders.models import Diagnosis
        post = self.diagnose(ds_reply(GOOD, tin=1200, tout=300))
        d = Diagnosis.objects.get()
        self.assertEqual((d.provider, d.model, d.input_tokens, d.output_tokens), ('deepseek', 'deepseek-chat', 1200, 300))
        self.assertEqual(d.result['severity'], GOOD['severity'])
        url, body, key = post.call_args.args
        self.assertEqual(url, 'https://api.deepseek.com/chat/completions')
        self.assertEqual((key, body['model'], body['response_format']), ('ds-key', 'deepseek-chat', {'type': 'json_object'}))
        self.assertIn('JSON', body['messages'][0]['content'])                 # JSON mode needs the word, and the schema is spelled out
        self.assertIn('stop_driving', body['messages'][0]['content'])
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), GOOD['summary'])

    def test_code_fences_and_extra_text_are_tolerated(self):
        import json
        from apps.workorders.models import Diagnosis
        self.diagnose(ds_reply('هذا التشخيص:\n```json\n' + json.dumps(GOOD, ensure_ascii=False) + '\n```'))
        self.assertEqual(Diagnosis.objects.count(), 1)

    def test_a_reply_that_breaks_the_schema_is_retried_once_and_tokens_add_up(self):
        from apps.workorders.models import Diagnosis
        bad = dict(GOOD, severity='خطر')                                     # Arabic instead of the enum value
        post = self.diagnose(ds_reply(bad, tin=100, tout=50), ds_reply(GOOD, tin=150, tout=60))
        d = Diagnosis.objects.get()
        self.assertEqual((d.input_tokens, d.output_tokens), (250, 110))
        self.assertEqual(post.call_count, 2)
        retry = post.call_args_list[1].args[1]['messages']
        self.assertEqual(retry[-2]['role'], 'assistant')
        self.assertIn('severity', retry[-1]['content'])                      # the model is told what was wrong

    def test_two_bad_replies_fail_cleanly_and_save_nothing(self):
        from apps.workorders.models import Diagnosis
        no_causes = {k: v for k, v in GOOD.items() if k != 'causes'}
        self.diagnose(ds_reply(no_causes), ds_reply('not json at all'))
        self.assertEqual(Diagnosis.objects.count(), 0)
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'class="msg error"')

    def test_provider_errors_show_friendly_messages(self):
        from apps.workorders.models import Diagnosis
        for status, body in ((401, {'error': 'bad key'}), (402, {'error': 'no balance'}), (500, {'error': 'x'}), (429, {})):
            self.diagnose((status, body))
        with mock.patch.object(ai, '_post_json', side_effect=OSError('no route')):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        self.assertEqual(Diagnosis.objects.count(), 0)
        for status, expected in ((401, 'غير متاح'), (500, 'تعذّر إتمام الطلب'), (429, 'مشغولة')):
            with mock.patch.object(ai, '_post_json', return_value=(status, {})):
                r = self.client.post(reverse('orders:diagnose', args=[self.o.pk]), follow=True)
            self.assertContains(r, expected)
        with mock.patch.object(ai, '_post_json', side_effect=OSError('no route')):
            r = self.client.post(reverse('orders:diagnose', args=[self.o.pk]), follow=True)
        self.assertContains(r, 'تعذر الاتصال')
        self.assertNotContains(r, 'deepseek')                                  # the provider is never named to users

    def test_truncated_reply_is_reported(self):
        from apps.workorders.models import Diagnosis
        self.diagnose(ds_reply(GOOD, finish='length'))
        self.assertEqual(Diagnosis.objects.count(), 0)

    def test_obd_and_customer_message_use_deepseek_too(self):
        with mock.patch.object(ai, '_post_json', return_value=ds_reply(OBD)):
            r = self.client.post(reverse('orders:obd'), {'code': 'p0301'})
        self.assertContains(r, 'فشل اشتعال')
        self.assertEqual(AiRequest.objects.get().provider, 'deepseek')
        with mock.patch.object(ai, '_post_json', return_value=ds_reply(GOOD)):
            self.client.post(reverse('orders:diagnose', args=[self.o.pk]))
        with mock.patch.object(ai, '_post_json', return_value=ds_reply('مرحباً، سيارتك تحتاج فحص الفرامل.')) as post:
            self.client.post(reverse('orders:explain', args=[self.o.pk]))
        self.assertNotIn('response_format', post.call_args.args[1])             # plain text: no JSON mode
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'سيارتك تحتاج فحص الفرامل')

    def test_image_features_are_hidden_and_refused_without_claude(self):
        f = SimpleUploadedFile('a.png', png_bytes(), content_type='image/png')
        self.client.post(reverse('orders:photo_add', args=[self.o.pk]), {'image': f, 'note': 'x'})
        page = self.client.get(reverse('orders:detail', args=[self.o.pk]))
        self.assertTrue(page.context['ai_enabled'])
        self.assertFalse(page.context['ai_vision'])
        self.assertNotContains(page, 'photo_analyze')
        self.assertNotContains(self.client.get(reverse('orders:quick')), 'id="plateShot"')
        photo = self.o.photos.get()
        with mock.patch.object(ai, '_post_json', side_effect=AssertionError('images never go to DeepSeek')):
            r = self.client.post(reverse('orders:quick_plate'), {'image': SimpleUploadedFile('p.png', png_bytes(), content_type='image/png')})
            self.client.post(reverse('orders:photo_analyze', args=[self.o.pk, photo.pk]))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(AiRequest.objects.count(), 0)

    def test_images_still_go_to_claude_when_both_keys_exist(self):
        with override_settings(ANTHROPIC_API_KEY='k'):
            f = SimpleUploadedFile('a.png', png_bytes(), content_type='image/png')
            self.client.post(reverse('orders:photo_add', args=[self.o.pk]), {'image': f, 'note': 'x'})
            photo = self.o.photos.get()
            fc = reply(PHOTO)
            with mock.patch.object(ai, 'get_client', return_value=fc), mock.patch.object(ai, '_post_json', side_effect=AssertionError):
                self.client.post(reverse('orders:photo_analyze', args=[self.o.pk, photo.pk]))
            self.assertEqual(AiRequest.objects.get().provider, 'anthropic')
            self.assertTrue(self.client.get(reverse('orders:detail', args=[self.o.pk])).context['ai_vision'])

    def test_enabled_flags(self):
        self.assertEqual((ai.is_enabled(), ai.vision_enabled()), (True, False))
        with override_settings(DEEPSEEK_API_KEY=''):
            self.assertFalse(ai.is_enabled())                                   # DeepSeek chosen but no key: off, even with a Claude key
            with override_settings(ANTHROPIC_API_KEY='k'):
                self.assertFalse(ai.is_enabled())
                self.assertTrue(ai.vision_enabled())
        with override_settings(AI_TEXT_PROVIDER='anthropic', ANTHROPIC_API_KEY='k'):
            self.assertTrue(ai.is_enabled())
        with override_settings(AI_TEXT_PROVIDER='nonsense', ANTHROPIC_API_KEY='k'):
            self.assertEqual(ai.text_provider(), 'anthropic')

    def test_platform_cost_uses_each_providers_price(self):
        from apps.console.views import _ai_cost
        from apps.workorders.models import Diagnosis
        Diagnosis.objects.create(order=self.o, result={}, provider='deepseek', input_tokens=1_000_000, output_tokens=1_000_000)
        Diagnosis.objects.create(order=self.o, result={}, provider='anthropic', input_tokens=1_000_000, output_tokens=1_000_000)
        calls, cost = _ai_cost()
        self.assertEqual(calls, 2)
        self.assertEqual(cost, round(4.0 + 20.0 + 0.3 + 1.2, 2))


class SchemaConformTests(TestCase):
    def test_conform_checks_types_enums_and_drops_extras(self):
        s = {'type': 'object', 'required': ['a', 'n'], 'properties': {
            'a': {'type': 'string', 'enum': ['x', 'y']}, 'n': {'type': 'number'}, 'l': {'type': 'array', 'items': {'type': 'string'}}}}
        self.assertEqual(ai._conform({'a': 'x', 'n': '2.5', 'l': [1, 'b'], 'extra': 1}, s), {'a': 'x', 'n': 2.5, 'l': ['1', 'b']})
        for bad in ({'a': 'z', 'n': 1}, {'a': 'x'}, {'a': 'x', 'n': 'abc'}, {'a': 'x', 'n': True}, {'a': 'x', 'n': 1, 'l': 'no'}, 'text'):
            with self.assertRaises(ValueError):
                ai._conform(bad, s)


class AiLanguageTests(TestCase):
    """An English interface must get English AI answers; the Arabic prompts stay as they are for Arabic users."""

    def test_english_interface_adds_the_english_output_rule(self):
        from django.utils import translation
        from . import ai
        with translation.override('en'):
            for prompt in (ai.SYSTEM_PROMPT, ai.OBD_SYSTEM, ai.PHOTO_SYSTEM, ai.EXPLAIN_SYSTEM):
                out = ai._in_user_language(prompt)
                self.assertTrue(out.startswith(prompt))
                self.assertIn('English', out)
            self.assertEqual(ai._in_user_language(ai.PLATE_SYSTEM), ai.PLATE_SYSTEM)   # plate reading has no prose

    def test_arabic_interface_keeps_the_prompt_untouched(self):
        from django.utils import translation
        from . import ai
        with translation.override('ar'):
            self.assertEqual(ai._in_user_language(ai.OBD_SYSTEM), ai.OBD_SYSTEM)
