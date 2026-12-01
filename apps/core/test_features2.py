"""Roadside help, message outbox, extra-work approvals, ratings, packages, purchasing, warranty, expenses,
activity log, export, backup/restore, PWA and the English UI of all of it."""
import io
import json
import re
import tempfile
import zipfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.models import ActivityLog, Expense, Notification
from apps.core.test_ops import order, shop
from apps.customers.models import Customer, PackagePurchase, ServicePackage, Vehicle
from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, StockMovement, Supplier
from apps.roadside.models import RoadsideRequest
from apps.roadside.triage import triage
from apps.workorders.models import OrderPhoto, ServiceRating, WorkOrder, WorkOrderItem
from apps.workorders.test_creative import png
from apps.workorders.warranty import active_warranties
from apps.workorders.models import OrderTechnician


class Base(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = shop('A')
        self.client.login(username='o_A', password='pass123')

    def staff(self, role, name='u2'):
        User.objects.create_user(name, password='pass123', workshop=self.ws, role=role)
        self.client.login(username=name, password='pass123')

    def public(self):
        self.client.logout()


# ───────────────────────── roadside ─────────────────────────
class TriageTests(TestCase):
    def test_worst_symptom_wins(self):
        self.assertEqual(triage(['noise', 'brakes'])[0], 'stop_driving')
        self.assertEqual(triage(['noise', 'engine_light'])[0], 'caution')
        self.assertEqual(triage(['fuel'])[0], 'ok')

    def test_unknown_codes_ignored_and_safety_rules_always_present(self):
        sev, advice = triage(['nonsense'])
        self.assertEqual(sev, 'caution')
        self.assertGreaterEqual(len(advice), 3)

    def test_most_severe_advice_first(self):
        self.assertIn('لا تواصل القيادة', triage(['fuel', 'brakes'])[1][0])


class RoadsidePublicTests(Base):
    def url(self):
        return reverse('sos', args=[self.v.token])

    def test_form_page_opens_without_login(self):
        self.public()
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="lat"')

    def test_unknown_token_404(self):
        self.public()
        self.assertEqual(self.client.get(reverse('sos', args=['x' * 32])).status_code, 404)

    def test_submit_with_location(self):
        self.public()
        r = self.client.post(self.url(), {'symptoms': ['brakes', 'noise'], 'note': 'on the highway', 'lat': '25.2854', 'lng': '51.5310', 'accuracy': '18'})
        req = RoadsideRequest.objects.get()
        self.assertRedirects(r, reverse('sos_status', args=[self.v.token, req.token]))
        self.assertEqual((req.lat, req.lng, req.accuracy, req.status), (25.2854, 51.531, 18, 'new'))
        self.assertEqual(req.contact_phone, self.c.phone)
        self.assertIn('google.com/maps?q=25.285400,51.531000', req.maps_url)

    def test_needs_a_symptom_or_a_note(self):
        self.public()
        r = self.client.post(self.url(), {'symptoms': [], 'note': ' '})
        self.assertEqual(RoadsideRequest.objects.count(), 0)
        self.assertContains(r, 'msg error')

    def test_half_location_is_dropped_and_bad_coordinates_rejected(self):
        self.public()
        self.client.post(self.url(), {'symptoms': ['noise'], 'lat': '25.1'})
        self.assertFalse(RoadsideRequest.objects.get().has_location)
        RoadsideRequest.objects.all().delete()
        self.client.post(self.url(), {'symptoms': ['noise'], 'lat': '999', 'lng': '10'})
        self.assertEqual(RoadsideRequest.objects.count(), 0)

    def test_unknown_symptom_code_rejected(self):
        self.public()
        self.client.post(self.url(), {'symptoms': ['hack']})
        self.assertEqual(RoadsideRequest.objects.count(), 0)

    def test_rate_limit_per_car(self):
        self.public()
        for _ in range(3):
            self.client.post(self.url(), {'symptoms': ['noise']})
        r = self.client.post(self.url(), {'symptoms': ['noise']})
        self.assertEqual(RoadsideRequest.objects.count(), 3)
        self.assertContains(r, 'msg error')

    def test_status_page_shows_advice_and_cancel_only_while_new(self):
        self.public()
        self.client.post(self.url(), {'symptoms': ['brakes']})
        req = RoadsideRequest.objects.get()
        page = self.client.get(reverse('sos_status', args=[self.v.token, req.token]))
        self.assertContains(page, 'لا تواصل القيادة')
        self.client.post(reverse('sos_status', args=[self.v.token, req.token]), {'action': 'cancel'})
        req.refresh_from_db()
        self.assertEqual(req.status, 'cancelled')
        req.status = 'dispatched'
        req.save()
        self.client.post(reverse('sos_status', args=[self.v.token, req.token]), {'action': 'cancel'})
        req.refresh_from_db()
        self.assertEqual(req.status, 'dispatched')  # cannot cancel a dispatched driver

    def test_status_page_needs_matching_vehicle_token(self):
        self.public()
        _, _, c2, v2 = shop('B')
        self.client.post(self.url(), {'symptoms': ['noise']})
        req = RoadsideRequest.objects.get()
        self.assertEqual(self.client.get(reverse('sos_status', args=[v2.token, req.token])).status_code, 404)

    def test_suspended_workshop_blocks_form(self):
        self.ws.is_active = False
        self.ws.save()
        self.public()
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_passport_links_to_sos_and_sticker_shows_emergency_phone(self):
        self.ws.emergency_phone = '77700000'
        self.ws.save()
        self.assertContains(self.client.get(reverse('passport', args=[self.v.token])), reverse('sos', args=[self.v.token]))
        self.assertContains(self.client.get(reverse('customers:sticker', args=[self.v.pk])), '77700000')


class RoadsideStaffTests(Base):
    def make(self, **kw):
        return RoadsideRequest.objects.create(workshop=self.ws, vehicle=self.v, symptoms=['brakes'], lat=25.3, lng=51.5, **kw)

    def test_list_detail_and_badge(self):
        r = self.make()
        self.assertEqual(self.client.get(reverse('roadside:list')).context['open_count'], 1)
        self.assertEqual(self.client.get(reverse('dashboard')).context['sos_new'], 1)
        self.assertContains(self.client.get(reverse('roadside:detail', args=[r.pk])), 'google.com/maps')
        self.assertEqual(self.client.get(reverse('roadside:list')).context['nav_sos'], 1)

    def test_technician_blocked_and_other_workshop_404(self):
        r = self.make()
        ws2, o2, c2, v2 = shop('B')
        other = RoadsideRequest.objects.create(workshop=ws2, vehicle=v2, symptoms=['noise'])
        self.assertEqual(self.client.get(reverse('roadside:detail', args=[other.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('roadside:update', args=[other.pk]), {'status': 'closed'}).status_code, 404)
        self.staff('technician')
        self.assertEqual(self.client.get(reverse('roadside:detail', args=[r.pk])).status_code, 403)

    def test_dispatch_needs_driver_and_queues_customer_message(self):
        r = self.make()
        self.client.post(reverse('roadside:update', args=[r.pk]), {'status': 'dispatched'})
        r.refresh_from_db()
        self.assertEqual(r.status, 'new')  # no driver name: refused
        self.client.post(reverse('roadside:update', args=[r.pk]), {'status': 'dispatched', 'driver_name': 'Sami', 'driver_phone': '555'})
        r.refresh_from_db()
        self.assertEqual((r.status, r.driver_name), ('dispatched', 'Sami'))
        n = Notification.objects.get(kind='sos:dispatched')
        self.assertIn('Sami', n.text)
        self.assertIn(r.token, n.text)
        self.assertTrue(ActivityLog.objects.filter(action='roadside_status').exists())

    def test_invalid_status_ignored(self):
        r = self.make()
        self.client.post(reverse('roadside:update', args=[r.pk]), {'status': 'hacked'})
        r.refresh_from_db()
        self.assertEqual(r.status, 'new')

    def test_to_order_creates_one_prefilled_order(self):
        r = self.make(note='smoke from bonnet')
        for _ in range(2):
            resp = self.client.post(reverse('roadside:to_order', args=[r.pk]))
        self.assertEqual(WorkOrder.objects.count(), 1)
        o = WorkOrder.objects.get()
        self.assertIn('smoke from bonnet', o.complaint)
        self.assertIn('google.com/maps', o.complaint)
        self.assertRedirects(resp, reverse('orders:detail', args=[o.pk]))
        r.refresh_from_db()
        self.assertEqual((r.order_id, r.status), (o.pk, 'towed'))

    def test_detail_gives_whatsapp_links(self):
        r = self.make(driver_name='Sami', driver_phone='55512399', status='dispatched')
        page = self.client.get(reverse('roadside:detail', args=[r.pk]))
        self.assertContains(page, 'https://wa.me/')
        self.assertTrue(page.context['wa_driver'].startswith('https://wa.me/97455512399'))


# ───────────────────────── outbox ─────────────────────────
class OutboxTests(Base):
    def test_status_change_queues_message_once_per_kind(self):
        o = order(self.ws, self.c, self.v)
        for _ in range(2):
            self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})
        self.assertEqual(Notification.objects.filter(kind='status:quoted').count(), 1)
        n = Notification.objects.get()
        self.assertIn(f'/t/{o.token}/', n.text)
        self.assertEqual((n.phone, n.status, n.order_id), (self.c.phone, 'pending', o.pk))

    def test_each_status_gets_its_own_message(self):
        o = order(self.ws, self.c, self.v)
        for st in ('quoted', 'approved', 'in_progress', 'ready', 'delivered', 'cancelled'):
            self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': st, 'reason': 'customer left'})
        self.assertEqual(Notification.objects.count(), 6)

    def test_switched_off_or_no_phone_queues_nothing(self):
        o = order(self.ws, self.c, self.v)
        self.ws.queue_notifications = False
        self.ws.save()
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'ready'})
        self.assertEqual(Notification.objects.count(), 0)
        self.ws.queue_notifications = True
        self.ws.save()
        Customer.objects.filter(pk=self.c.pk).update(phone='  ')
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'delivered'})
        self.assertEqual(Notification.objects.count(), 0)

    def test_send_marks_sent_and_opens_whatsapp(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})
        n = Notification.objects.get()
        r = self.client.post(reverse('notification_send', args=[n.pk]))
        self.assertTrue(r['Location'].startswith('https://wa.me/97455512345'))
        n.refresh_from_db()
        self.assertEqual(n.status, 'sent')
        self.assertIsNotNone(n.sent_at)

    def test_skip_get_not_allowed_and_isolation(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})
        n = Notification.objects.get()
        self.assertEqual(self.client.get(reverse('notification_send', args=[n.pk])).status_code, 405)
        self.client.post(reverse('notification_skip', args=[n.pk]))
        n.refresh_from_db()
        self.assertEqual(n.status, 'skipped')
        ws2, o2, _, _ = shop('B')
        self.client.login(username='o_B', password='pass123')
        self.assertEqual(self.client.post(reverse('notification_send', args=[n.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('notifications')), n.text[:20])

    def test_technician_cannot_open_outbox(self):
        self.staff('technician')
        self.assertEqual(self.client.get(reverse('notifications')).status_code, 403)

    def test_nav_counts_pending(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})
        self.assertEqual(self.client.get(reverse('notifications')).context['nav_notif'], 1)


# ───────────────────────── extras, photos, ratings ─────────────────────────
class ExtraWorkTests(Base):
    def setUp(self):
        super().setUp()
        self.o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=self.o, kind='labor', description='Base', quantity=1, unit_price=100)

    def add_extra(self, **kw):
        data = {'kind': 'part', 'description': 'Rotor', 'quantity': '1', 'unit_price': '80'}
        data.update(kw)
        return self.client.post(reverse('orders:extra_add', args=[self.o.pk]), data)

    def test_pending_extra_not_in_total_until_customer_approves(self):
        self.add_extra()
        x = self.o.items.get(description='Rotor')
        self.assertEqual((x.approval, self.o.total), ('pending', Decimal('100')))
        self.public()
        self.client.post(reverse('track', args=[self.o.token]), {'action': 'approve_extra', 'item': x.pk})
        x.refresh_from_db()
        self.assertEqual(x.approval, 'approved')
        self.assertEqual(WorkOrder.objects.get(pk=self.o.pk).total, Decimal('180'))

    def test_decline_keeps_total(self):
        self.add_extra()
        x = self.o.items.get(description='Rotor')
        self.public()
        self.client.post(reverse('track', args=[self.o.token]), {'action': 'decline_extra', 'item': x.pk})
        x.refresh_from_db()
        self.assertEqual((x.approval, WorkOrder.objects.get(pk=self.o.pk).total), ('declined', Decimal('100')))

    def test_customer_cannot_approve_another_orders_item_or_a_normal_item(self):
        self.add_extra()
        other = order(self.ws, self.c, self.v, status='in_progress')
        y = WorkOrderItem.objects.create(order=other, kind='labor', description='Y', quantity=1, unit_price=5, approval='pending')
        self.public()
        self.client.post(reverse('track', args=[self.o.token]), {'action': 'approve_extra', 'item': y.pk})
        y.refresh_from_db()
        self.assertEqual(y.approval, 'pending')
        base = self.o.items.get(description='Base')
        self.client.post(reverse('track', args=[self.o.token]), {'action': 'decline_extra', 'item': base.pk})
        base.refresh_from_db()
        self.assertEqual(base.approval, 'approved')  # only pending lines can be answered

    def test_queues_message_with_link(self):
        self.add_extra()
        n = Notification.objects.get(kind='extra')
        self.assertIn(f'/t/{self.o.token}/', n.text)

    def test_not_allowed_before_approval_after_invoice_or_when_delivered(self):
        for st in ('received', 'quoted', 'delivered', 'cancelled'):
            WorkOrder.objects.filter(pk=self.o.pk).update(status=st)
            self.add_extra(description=f'x-{st}')
        self.assertFalse(self.o.items.filter(description__startswith='x-').exists())
        WorkOrder.objects.filter(pk=self.o.pk).update(status='ready')
        Invoice.objects.create(workshop=self.ws, order=self.o)
        self.add_extra(description='late')
        self.assertFalse(self.o.items.filter(description='late').exists())

    def test_customer_cannot_answer_after_invoice(self):
        self.add_extra()
        x = self.o.items.get(description='Rotor')
        Invoice.objects.create(workshop=self.ws, order=self.o)
        self.public()
        self.client.post(reverse('track', args=[self.o.token]), {'action': 'approve_extra', 'item': x.pk})
        x.refresh_from_db()
        self.assertEqual(x.approval, 'pending')

    def test_pending_extra_can_be_withdrawn_on_locked_order_but_normal_item_cannot(self):
        self.add_extra()
        x, base = self.o.items.get(description='Rotor'), self.o.items.get(description='Base')
        self.client.post(reverse('orders:item_delete', args=[self.o.pk, base.pk]))
        self.assertTrue(WorkOrderItem.objects.filter(pk=base.pk).exists())
        self.client.post(reverse('orders:item_delete', args=[self.o.pk, x.pk]))
        self.assertFalse(WorkOrderItem.objects.filter(pk=x.pk).exists())

    def test_only_approved_lines_billed_and_deducted(self):
        part = Part.objects.create(workshop=self.ws, name='Rotor', quantity=10, cost=30, price=80)
        WorkOrderItem.objects.create(order=self.o, kind='part', description='Rotor', quantity=2, unit_price=80, part=part, approval='declined')
        WorkOrderItem.objects.create(order=self.o, kind='part', description='Rotor', quantity=1, unit_price=80, part=part, approval='approved')
        self.client.post(reverse('orders:set_status', args=[self.o.pk]), {'status': 'delivered'})
        part.refresh_from_db()
        self.assertEqual(part.quantity, Decimal('9'))  # only the approved one left the shelf
        self.client.post(reverse('invoices:create', args=[self.o.pk]))
        inv = Invoice.objects.get()
        self.assertEqual(inv.total, Decimal('180'))
        self.assertNotContains(self.client.get(reverse('invoices:print', args=[inv.pk])), '160')

    def test_track_page_shows_pending_extra_with_buttons_and_photo(self):
        ph = OrderPhoto.objects.create(order=self.o, image=SimpleUploadedFile('a.png', png(), 'image/png'), note='worn')
        self.add_extra(photo=ph.pk)
        self.public()
        page = self.client.get(reverse('track', args=[self.o.token]))
        self.assertContains(page, 'approve_extra')
        self.assertContains(page, 'Rotor')
        self.assertEqual(page.context['extras'][0].photo_id, ph.pk)

    def test_warranty_days_saved_on_item(self):
        self.add_extra(warranty_days='90')
        self.assertEqual(self.o.items.get(description='Rotor').warranty_days, 90)


class PhotoVisibilityTests(Base):
    def setUp(self):
        super().setUp()
        self.o = order(self.ws, self.c, self.v, status='in_progress')

    def upload(self, **kw):
        data = {'image': SimpleUploadedFile('a.png', png(), 'image/png'), 'note': 'n', 'stage': 'before'}
        data.update(kw)
        self.client.post(reverse('orders:photo_add', args=[self.o.pk]), data)

    def test_private_by_default_public_when_ticked_and_toggle(self):
        self.upload()
        self.upload(public='on', stage='after')
        ph_private, ph_public = self.o.photos.order_by('id')
        self.assertEqual((ph_private.public, ph_public.public, ph_public.stage), (False, True, 'after'))
        self.public()
        self.assertEqual(len(self.client.get(reverse('track', args=[self.o.token])).context['photos']), 1)
        self.client.login(username='o_A', password='pass123')
        self.client.post(reverse('orders:photo_toggle', args=[self.o.pk, ph_private.pk]))
        ph_private.refresh_from_db()
        self.assertTrue(ph_private.public)

    def test_toggle_other_workshop_photo_404(self):
        ws2, o2, c2, v2 = shop('B')
        o = order(ws2, c2, v2)
        ph = OrderPhoto.objects.create(order=o, image=SimpleUploadedFile('a.png', png(), 'image/png'))
        self.assertEqual(self.client.post(reverse('orders:photo_toggle', args=[o.pk, ph.pk])).status_code, 404)


class RatingTests(Base):
    def setUp(self):
        super().setUp()
        self.o = order(self.ws, self.c, self.v, status='delivered')

    def rate(self, stars, comment=''):
        self.public()
        return self.client.post(reverse('track', args=[self.o.token]), {'action': 'rate', 'stars': stars, 'comment': comment})

    def test_rating_saved_once(self):
        self.rate(5, 'great')
        self.rate(1, 'second try')
        r = ServiceRating.objects.get()
        self.assertEqual((r.stars, r.comment, r.workshop_id), (5, 'great', self.ws.pk))

    def test_invalid_stars_and_wrong_status_rejected(self):
        for bad in ('0', '6', 'x', ''):
            self.rate(bad)
        self.assertEqual(ServiceRating.objects.count(), 0)
        WorkOrder.objects.filter(pk=self.o.pk).update(status='ready')
        self.rate(5)
        self.assertEqual(ServiceRating.objects.count(), 0)

    def test_comment_is_capped(self):
        self.rate(4, 'x' * 1000)
        self.assertEqual(len(ServiceRating.objects.get().comment), 300)

    def test_dashboard_and_report_show_average(self):
        ServiceRating.objects.create(workshop=self.ws, order=self.o, stars=5)
        o2 = order(self.ws, self.c, self.v, status='delivered')
        ServiceRating.objects.create(workshop=self.ws, order=o2, stars=4, comment='ok')
        self.client.login(username='o_A', password='pass123')
        d = self.client.get(reverse('dashboard')).context
        self.assertEqual((d['rating_avg'], d['rating_n']), (4.5, 2))
        rep = self.client.get(reverse('reports:overview')).context
        self.assertEqual((rep['rating_avg'], rep['rating_n']), (4.5, 2))
        self.assertEqual(len(rep['recent_ratings']), 2)

    def test_staff_sees_rating_on_order(self):
        ServiceRating.objects.create(workshop=self.ws, order=self.o, stars=3, comment='fine')
        self.assertContains(self.client.get(reverse('orders:detail', args=[self.o.pk])), 'fine')


# ───────────────────────── packages ─────────────────────────
class PackageTests(Base):
    def make_pkg(self, **kw):
        d = dict(workshop=self.ws, name='5 oil changes', price=Decimal('300'), sessions=3, valid_days=100)
        d.update(kw)
        return ServicePackage.objects.create(**d)

    def test_create_validates(self):
        for bad in ({'name': '', 'price': '1', 'sessions': '3'}, {'name': 'x', 'price': '-5', 'sessions': '3'},
                    {'name': 'x', 'price': '1', 'sessions': '0'}, {'name': 'x', 'price': 'abc', 'sessions': '3'},
                    {'name': 'x', 'price': '1', 'sessions': '500'}):
            self.client.post(reverse('customers:packages'), dict(bad, valid_days='365'))
        self.assertEqual(ServicePackage.objects.count(), 0)
        self.client.post(reverse('customers:packages'), {'name': 'Pack', 'price': '120', 'sessions': '4', 'valid_days': '200'})
        self.assertEqual(ServicePackage.objects.get().sessions, 4)

    def test_sell_sets_expiry_and_balance(self):
        p = self.make_pkg()
        self.client.post(reverse('customers:package_sell'), {'customer': self.c.pk, 'package': p.pk})
        b = PackagePurchase.objects.get()
        self.assertEqual((b.remaining, b.price_paid, b.expires_on), (3, Decimal('300'), timezone.localdate() + timedelta(days=100)))

    def test_sell_rejects_other_workshops_customer_and_inactive_package(self):
        p = self.make_pkg()
        ws2, o2, c2, v2 = shop('B')
        self.client.post(reverse('customers:package_sell'), {'customer': c2.pk, 'package': p.pk})
        self.client.post(reverse('customers:package_toggle', args=[p.pk]))
        self.client.post(reverse('customers:package_sell'), {'customer': self.c.pk, 'package': p.pk})
        self.assertEqual(PackagePurchase.objects.count(), 0)

    def test_redeem_adds_free_line_decrements_and_delete_gives_back(self):
        p = self.make_pkg()
        buy = PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=p, remaining=2, price_paid=300,
                                             expires_on=timezone.localdate() + timedelta(days=10))
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:use_package', args=[o.pk, buy.pk]))
        buy.refresh_from_db()
        item = o.items.get()
        self.assertEqual((buy.remaining, item.unit_price, o.total), (1, 0, Decimal('0')))
        self.client.post(reverse('orders:item_delete', args=[o.pk, item.pk]))
        buy.refresh_from_db()
        self.assertEqual(buy.remaining, 2)

    def test_expired_or_used_up_package_cannot_be_redeemed(self):
        p = self.make_pkg()
        old = PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=p, remaining=2, price_paid=1, expires_on=timezone.localdate() - timedelta(days=1))
        empty = PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=p, remaining=0, price_paid=1, expires_on=timezone.localdate() + timedelta(days=9))
        o = order(self.ws, self.c, self.v)
        for b in (old, empty):
            self.client.post(reverse('orders:use_package', args=[o.pk, b.pk]))
        self.assertEqual(o.items.count(), 0)

    def test_cannot_redeem_another_customers_package_or_on_locked_order(self):
        p = self.make_pkg()
        c2 = Customer.objects.create(workshop=self.ws, name='Other', phone='5')
        theirs = PackagePurchase.objects.create(workshop=self.ws, customer=c2, package=p, remaining=2, price_paid=1, expires_on=timezone.localdate() + timedelta(days=9))
        mine = PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=p, remaining=2, price_paid=1, expires_on=timezone.localdate() + timedelta(days=9))
        o = order(self.ws, self.c, self.v)
        self.assertEqual(self.client.post(reverse('orders:use_package', args=[o.pk, theirs.pk])).status_code, 404)
        WorkOrder.objects.filter(pk=o.pk).update(status='approved')
        self.client.post(reverse('orders:use_package', args=[o.pk, mine.pk]))
        mine.refresh_from_db()
        self.assertEqual(mine.remaining, 2)

    def test_package_sales_flow_into_report_net_profit(self):
        p = self.make_pkg()
        PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=p, remaining=3, price_paid=300, expires_on=timezone.localdate() + timedelta(days=9))
        Expense.objects.create(workshop=self.ws, category='rent', amount=120, date=timezone.localdate())
        rep = self.client.get(reverse('reports:overview')).context
        self.assertEqual((rep['packages_sold'], rep['expenses'], rep['net']), (Decimal('300'), Decimal('120'), Decimal('180')))


# ───────────────────────── purchasing ─────────────────────────
class PurchasingTests(Base):
    def setUp(self):
        super().setUp()
        self.sup = Supplier.objects.create(workshop=self.ws, name='AutoParts', phone='55500001')
        self.low1 = Part.objects.create(workshop=self.ws, name='Filter', quantity=1, min_quantity=4, cost=10, supplier=self.sup)
        self.low2 = Part.objects.create(workshop=self.ws, name='Pads', quantity=0, min_quantity=2, cost=50)  # no supplier
        Part.objects.create(workshop=self.ws, name='Fine', quantity=50, min_quantity=2)

    def test_from_low_groups_by_supplier_with_top_up_quantity(self):
        self.client.post(reverse('inventory:po_from_low'))
        self.assertEqual(PurchaseOrder.objects.count(), 2)
        po = PurchaseOrder.objects.get(supplier=self.sup)
        line = po.lines.get()
        self.assertEqual((line.part_id, line.quantity, line.unit_cost), (self.low1.pk, Decimal('7'), Decimal('10')))  # 4*2 - 1

    def test_parts_already_on_open_order_are_not_duplicated(self):
        self.client.post(reverse('inventory:po_from_low'))
        self.client.post(reverse('inventory:po_from_low'))
        self.assertEqual(PurchaseOrder.objects.count(), 2)

    def test_receive_updates_stock_cost_and_trail_once(self):
        self.client.post(reverse('inventory:po_from_low'))
        po = PurchaseOrder.objects.get(supplier=self.sup)
        line = po.lines.get()
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'save', f'qty_{line.pk}': '10', f'cost_{line.pk}': '12.5', 'supplier': self.sup.pk})
        for _ in range(2):
            self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'receive'})
        self.low1.refresh_from_db()
        po.refresh_from_db()
        # moving average: (1 on hand @10 + 10 received @12.50) / 11
        self.assertEqual((self.low1.quantity, self.low1.cost, po.status), (Decimal('11'), Decimal('12.27'), 'received'))
        self.assertEqual(StockMovement.objects.filter(part=self.low1, reason='receive').count(), 1)

    def test_received_order_is_locked_and_cancel_works_on_draft(self):
        self.client.post(reverse('inventory:po_from_low'))
        po = PurchaseOrder.objects.get(supplier=self.sup)
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'receive'})
        line = po.lines.get()
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'save', f'qty_{line.pk}': '99'})
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'cancel'})
        po.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual((po.status, line.quantity), ('received', Decimal('7')))

    def test_add_line_remove_line_and_bad_numbers(self):
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=self.sup)
        fine = Part.objects.get(name='Fine')
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'add', 'part': fine.pk, 'quantity': '3'})
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'add', 'part': fine.pk, 'quantity': '3'})  # duplicate ignored
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'add', 'part': self.low1.pk, 'quantity': 'zzz'})
        self.assertEqual(po.lines.count(), 1)
        line = po.lines.get()
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'save', f'qty_{line.pk}': 'abc'})
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal('3'))
        self.client.post(reverse('inventory:po_update', args=[po.pk]), {'action': 'save', f'remove_{line.pk}': 'on'})
        self.assertEqual(po.lines.count(), 0)

    def test_numbers_are_per_workshop_and_other_workshop_blocked(self):
        ws2, o2, _, _ = shop('B')
        a = PurchaseOrder.objects.create(workshop=self.ws)
        b = PurchaseOrder.objects.create(workshop=ws2)
        self.assertEqual((a.number, b.number), (1, 1))
        self.assertEqual(self.client.get(reverse('inventory:po_detail', args=[b.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('inventory:po_update', args=[b.pk]), {'action': 'receive'}).status_code, 404)

    def test_supplier_whatsapp_text_lists_lines(self):
        self.client.post(reverse('inventory:po_from_low'))
        po = PurchaseOrder.objects.get(supplier=self.sup)
        wa = self.client.get(reverse('inventory:po_detail', args=[po.pk])).context['wa']
        self.assertTrue(wa.startswith('https://wa.me/97455500001'))
        self.assertIn('Filter', wa)

    def test_part_form_only_offers_own_suppliers(self):
        ws2, _, _, _ = shop('B')
        Supplier.objects.create(workshop=ws2, name='Rival')
        page = self.client.get(reverse('inventory:create'))
        self.assertContains(page, 'AutoParts')
        self.assertNotContains(page, 'Rival')

    def test_supplier_crud(self):
        self.client.post(reverse('inventory:supplier_new'), {'name': 'New', 'phone': '1', 'notes': ''})
        s = Supplier.objects.get(name='New')
        self.client.post(reverse('inventory:supplier_edit', args=[s.pk]), {'name': 'Renamed', 'phone': '1', 'notes': ''})
        s.refresh_from_db()
        self.assertEqual(s.name, 'Renamed')
        self.assertEqual(s.workshop_id, self.ws.pk)


# ───────────────────────── warranty ─────────────────────────
class WarrantyTests(Base):
    def delivered(self, days_ago, warranty):
        o = order(self.ws, self.c, self.v, status='delivered')
        WorkOrder.objects.filter(pk=o.pk).update(delivered_at=timezone.now() - timedelta(days=days_ago))
        WorkOrderItem.objects.create(order=o, kind='part', description=f'Part {days_ago}', quantity=1, unit_price=10, warranty_days=warranty)
        return o

    def test_only_unexpired_warranties_listed_soonest_first(self):
        self.delivered(10, 90)
        self.delivered(100, 90)   # expired 10 days ago
        self.delivered(5, 20)
        self.delivered(5, 0)      # no warranty
        got = [(i.description, ends) for i, ends in active_warranties(self.v)]
        self.assertEqual([g[0] for g in got], ['Part 5', 'Part 10'])
        self.assertEqual(got[0][1], timezone.localdate() + timedelta(days=15))

    def test_declined_or_undelivered_lines_do_not_count(self):
        o = self.delivered(1, 30)
        o.items.update(approval='declined')
        o2 = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=o2, kind='part', description='x', quantity=1, unit_price=1, warranty_days=30)
        self.assertEqual(active_warranties(self.v), [])

    def test_banner_on_new_order_and_in_passport(self):
        self.delivered(2, 60)
        o = order(self.ws, self.c, self.v)
        self.assertContains(self.client.get(reverse('orders:detail', args=[o.pk])), 'Part 2')
        self.public()
        self.assertContains(self.client.get(reverse('passport', args=[self.v.token])), 'Part 2')

    def test_no_banner_without_warranty(self):
        o = order(self.ws, self.c, self.v)
        self.assertNotContains(self.client.get(reverse('orders:detail', args=[o.pk])), 'warnbox')


# ───────────────────────── expenses, activity, export ─────────────────────────
class ExpenseTests(Base):
    def test_add_filter_by_month_delete_and_owner_only(self):
        self.client.get(reverse('finance:cashboxes'))
        from apps.finance.services import default_cashbox
        box = default_cashbox(self.ws.pk, 'cash')
        box.opening_balance = 1000
        box.save()
        today = timezone.localdate()
        self.client.post(reverse('expenses'), {'category': 'rent', 'amount': '500', 'date': today.isoformat(), 'note': 'Nov'})
        self.client.post(reverse('expenses'), {'category': 'other', 'amount': '40', 'date': (today.replace(day=1) - timedelta(days=3)).isoformat()})
        r = self.client.get(reverse('expenses'))
        self.assertEqual((len(r.context['items']), r.context['total']), (1, Decimal('500')))
        e = Expense.objects.get(category='rent')
        self.client.post(reverse('expense_delete', args=[e.pk]))
        self.assertEqual(Expense.objects.count(), 1)
        self.staff('advisor')
        self.assertEqual(self.client.get(reverse('expenses')).status_code, 403)

    def test_invalid_input_rejected(self):
        for bad in ({'category': 'rent', 'amount': '0', 'date': '2026-01-01'}, {'category': 'zzz', 'amount': '5', 'date': '2026-01-01'},
                    {'category': 'rent', 'amount': 'x', 'date': '2026-01-01'}, {'category': 'rent', 'amount': '5', 'date': 'nope'}):
            self.client.post(reverse('expenses'), bad)
        self.assertEqual(Expense.objects.count(), 0)

    def test_other_workshop_cannot_delete(self):
        ws2, o2, _, _ = shop('B')
        e = Expense.objects.create(workshop=ws2, category='rent', amount=1, date=timezone.localdate())
        self.assertEqual(self.client.post(reverse('expense_delete', args=[e.pk])).status_code, 404)

    def test_net_profit_subtracts_expenses(self):
        o = order(self.ws, self.c, self.v, status='delivered')
        WorkOrderItem.objects.create(order=o, kind='labor', description='W', quantity=1, unit_price=400)
        Invoice.objects.create(workshop=self.ws, order=o)
        Expense.objects.create(workshop=self.ws, category='rent', amount=150, date=timezone.localdate())
        self.assertEqual(self.client.get(reverse('reports:overview')).context['net'], Decimal('250'))


class ActivityLogTests(Base):
    def test_sensitive_actions_are_logged_with_user(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:item_add', args=[o.pk]), {'kind': 'labor', 'description': 'Job', 'quantity': '1', 'unit_price': '100'})
        item = o.items.get()
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'approved'})
        self.client.post(reverse('invoices:create', args=[o.pk]))
        inv = Invoice.objects.get()
        self.client.post(reverse('invoices:pay', args=[inv.pk]), {'amount': '40', 'method': 'cash'})
        p = Part.objects.create(workshop=self.ws, name='P', quantity=5)
        self.client.post(reverse('inventory:move'), {'kind': 'damage', 'part': p.pk, 'quantity': '2'})
        actions = set(ActivityLog.objects.filter(workshop=self.ws).values_list('action', flat=True))
        self.assertTrue({'item_add', 'order_status', 'invoice_create', 'payment_add', 'stock_move'} <= actions, actions)
        self.assertEqual(ActivityLog.objects.filter(action='payment_add').get().user_id, self.owner.pk)

    def test_item_delete_logged_even_though_row_is_gone(self):
        o = order(self.ws, self.c, self.v)
        WorkOrderItem.objects.create(order=o, kind='labor', description='Secret job', quantity=1, unit_price=9)
        i = o.items.get()
        self.client.post(reverse('orders:item_delete', args=[o.pk, i.pk]))
        self.assertTrue(ActivityLog.objects.filter(action='item_delete', detail__contains='Secret job').exists())

    def test_page_is_owner_only_and_tenant_scoped(self):
        ActivityLog.objects.create(workshop=self.ws, action='x', target='mine')
        ws2, o2, _, _ = shop('B')
        ActivityLog.objects.create(workshop=ws2, action='x', target='theirs')
        page = self.client.get(reverse('activity'))
        self.assertContains(page, 'mine')
        self.assertNotContains(page, 'theirs')
        self.staff('advisor')
        self.assertEqual(self.client.get(reverse('activity')).status_code, 403)


class ExportTests(Base):
    def test_zip_has_only_own_data_and_excel_friendly_encoding(self):
        ws2, o2, c2, v2 = shop('B')
        Customer.objects.filter(pk=c2.pk).update(name='Competitor Customer')
        Customer.objects.filter(pk=self.c.pk).update(name='عميل عربي')
        r = self.client.get(reverse('export_data'))
        self.assertEqual(r['Content-Type'], 'application/zip')
        z = zipfile.ZipFile(io.BytesIO(r.content))
        self.assertEqual(set(z.namelist()), {
            'customers.csv', 'vehicles.csv', 'work_orders.csv', 'order_items.csv', 'invoices.csv', 'payments.csv', 'parts.csv', 'expenses.csv',
            'cashboxes.csv', 'ledger.csv', 'vouchers.csv', 'stock_movements.csv', 'suppliers.csv', 'purchase_orders.csv', 'employees.csv',
            'advances.csv', 'bonuses_deductions.csv', 'payslips.csv', 'invoice_edits.csv'})
        raw = z.read('customers.csv')
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        text = raw.decode('utf-8-sig')
        self.assertIn('عميل عربي', text)
        self.assertNotIn('Competitor', text)

    def test_books_stock_and_staff_are_exported_and_stay_private(self):
        from apps.finance.models import Cashbox
        from apps.finance.services import default_cashbox
        from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, Supplier, move_stock
        from apps.payroll import services as pay
        from apps.payroll.models import Employee
        today = timezone.localdate()
        box = default_cashbox(self.ws.pk, 'cash')
        sup = Supplier.objects.create(workshop=self.ws, name='Parts Co')
        part = Part.objects.create(workshop=self.ws, name='Brake pad', quantity=0, cost=0)
        move_stock(part, 4, 'purchase', unit_cost=25, supplier=sup, cashbox=box)
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=sup)
        PurchaseLine.objects.create(po=po, part=part, quantity=2, unit_cost=25)
        emp = Employee.objects.create(workshop=self.ws, name='Sam Worker', rate=100)
        adv = pay.create_advance(self.ws, self.owner, emp, 50, today, box, 'x')
        slip = pay.create_payslip(self.ws, self.owner, emp, today, today, 100, box, advance_ids=[adv.pk])
        pay.pay_payslip(slip)
        ws2, o2, _c, _v = shop('B')
        other_box = default_cashbox(ws2.pk, 'cash')
        Employee.objects.create(workshop=ws2, name='Competitor Worker', rate=1)
        move_stock(Part.objects.create(workshop=ws2, name='Secret part', quantity=0), 1, 'purchase', unit_cost=9, cashbox=other_box)
        z = zipfile.ZipFile(io.BytesIO(self.client.get(reverse('export_data')).content))
        text = {n: z.read(n).decode('utf-8-sig') for n in z.namelist()}
        self.assertIn('Brake pad', text['stock_movements.csv'])
        self.assertIn('Parts Co', text['purchase_orders.csv'])
        self.assertIn('Sam Worker', text['employees.csv'])
        self.assertIn('Sam Worker', text['payslips.csv'])
        self.assertIn('staff_payment', text['ledger.csv'])
        self.assertIn('advance', text['ledger.csv'])
        self.assertIn('average_cost', text['parts.csv'])
        for name, body in text.items():
            self.assertNotIn('Competitor', body, name)
            self.assertNotIn('Secret part', body, name)

    def test_owner_only(self):
        self.staff('advisor')
        self.assertEqual(self.client.get(reverse('export_data')).status_code, 403)


# ───────────────────────── backup / restore ─────────────────────────
class BackupTests(TestCase):
    def test_round_trip_and_media(self):
        ws, owner, c, v = shop('A')
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=Path(tmp) / 'media'):
            media = Path(tmp) / 'media'
            media.mkdir()
            (media / 'photo.txt').write_text('hello')
            out = Path(tmp) / 'bk'
            call_command('backup', dir=str(out), verbosity=0)
            dbs = list(out.glob('banan-*.json.gz'))
            self.assertEqual(len(dbs), 1)
            self.assertEqual(len(list(out.glob('banan-*.media.tar.gz'))), 1)
            Customer.objects.all().delete()
            self.assertEqual(Customer.objects.count(), 0)
            (media / 'photo.txt').unlink()
            call_command('restore', str(dbs[0]), yes=True, verbosity=0)
            self.assertEqual(Customer.objects.get().name, 'John Smith')
            self.assertEqual((media / 'photo.txt').read_text(), 'hello')

    def test_restore_needs_confirmation_and_existing_file(self):
        with self.assertRaises(CommandError):
            call_command('restore', 'nope.json.gz', yes=True)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'x.json.gz'
            f.write_bytes(b'')
            with self.assertRaises(CommandError):
                call_command('restore', str(f))

    def test_retention_keeps_newest_sets(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for stamp in ('20260101-000000', '20260102-000000', '20260103-000000'):
                (out / f'banan-{stamp}.json.gz').write_bytes(b'x')
                (out / f'banan-{stamp}.media.tar.gz').write_bytes(b'x')
            call_command('backup', dir=str(out), keep=2, no_media=True, verbosity=0)
            names = sorted(p.name for p in out.glob('banan-*.json.gz'))
            self.assertEqual(len(names), 2)
            self.assertNotIn('banan-20260101-000000.json.gz', names)
            self.assertFalse((out / 'banan-20260101-000000.media.tar.gz').exists())


# ───────────────────────── PWA ─────────────────────────
class PwaTests(Base):
    def test_manifest_valid_and_icons_exist(self):
        from django.conf import settings
        r = self.client.get(reverse('manifest'))
        self.assertEqual(r['Content-Type'], 'application/manifest+json')
        m = json.loads(r.content)
        self.assertEqual((m['display'], m['start_url']), ('standalone', '/'))
        sizes = {i['sizes'] for i in m['icons']}
        self.assertEqual(sizes, {'192x192', '512x512'})
        for f in ('icon-192.png', 'icon-512.png'):
            self.assertTrue((settings.BASE_DIR / 'static' / 'img' / f).exists())

    def test_service_worker_scope_and_content(self):
        self.public()
        r = self.client.get('/sw.js')
        self.assertEqual(r['Content-Type'], 'application/javascript')
        self.assertEqual(r['Service-Worker-Allowed'], '/')
        body = r.content.decode()
        self.assertIn(reverse('offline'), body)
        self.assertIn(reverse('orders:quick'), body)
        self.assertIn("'GET'", body)  # never touches POSTs

    def test_offline_page_public(self):
        self.public()
        self.assertContains(self.client.get(reverse('offline')), reverse('orders:quick'))

    def test_quick_form_is_offline_capable_and_scripts_loaded(self):
        page = self.client.get(reverse('orders:quick'))
        self.assertContains(page, 'data-offline')
        self.assertContains(page, 'js/offline.js')
        self.assertContains(page, 'rel="manifest"')

    def test_offline_js_ships(self):
        from django.conf import settings
        self.assertTrue((settings.BASE_DIR / 'static' / 'js' / 'offline.js').exists())


# ───────────────────────── settings / payment instructions ─────────────────────────
class SettingsTests(Base):
    def test_new_settings_saved_and_shown_on_public_invoice(self):
        form = {'name': 'Shop A', 'phone': '1', 'emergency_phone': '999', 'address': '', 'tax_number': '', 'invoice_footer': '',
                'payment_instructions': 'IBAN QA00TEST', 'currency': 'QAR', 'timezone': 'Asia/Qatar', 'phone_country_code': '974',
                'service_interval_km': '5000', 'service_interval_months': '6', 'queue_notifications': 'on'}
        self.client.post(reverse('workshop_settings'), form)
        self.ws.refresh_from_db()
        self.assertEqual((self.ws.emergency_phone, self.ws.payment_instructions), ('999', 'IBAN QA00TEST'))
        o = order(self.ws, self.c, self.v, status='delivered')
        WorkOrderItem.objects.create(order=o, kind='labor', description='W', quantity=1, unit_price=100)
        inv = Invoice.objects.create(workshop=self.ws, order=o)
        self.public()
        self.assertContains(self.client.get(reverse('verify_invoice', args=[inv.token])), 'IBAN QA00TEST')
        Payment.objects.create(invoice=inv, amount=100)
        self.assertNotContains(self.client.get(reverse('verify_invoice', args=[inv.token])), 'IBAN QA00TEST')  # fully paid


# ───────────────────────── English UI of the new screens ─────────────────────────
class EnglishUiNewScreensTests(Base):
    ALLOWED = ('قطر', 'قطـر')

    def leaks(self, html):
        html = re.sub(r'<(script|style)\b.*?</\1>', '', html, flags=re.S)
        html = re.sub(r'<svg\b.*?</svg>', '', html, flags=re.S)
        html = re.sub(r'<form class="langsw".*?</form>', '', html, flags=re.S)
        html = re.sub(r'<a class="cust-lang".*?</a>', '', html, flags=re.S)   # the customer pages' switch names Arabic in Arabic
        for w in self.ALLOWED:
            html = html.replace(w, '')
        return re.findall(r'[^<>\n]{0,25}[؀-ۿ]+[^<>\n]{0,25}', html)

    def test_screens_have_no_arabic_in_english(self):
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        sup = Supplier.objects.create(workshop=self.ws, name='Sup', phone='1')
        part = Part.objects.create(workshop=self.ws, name='Filter', quantity=0, min_quantity=2, cost=3, supplier=sup)
        po = PurchaseOrder.objects.create(workshop=self.ws, supplier=sup)
        PurchaseLine.objects.create(po=po, part=part, quantity=2, unit_cost=3)
        pkg = ServicePackage.objects.create(workshop=self.ws, name='Pack', price=10, sessions=2)
        PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=pkg, remaining=2, price_paid=10, expires_on=timezone.localdate() + timedelta(days=5))
        req = RoadsideRequest.objects.create(workshop=self.ws, vehicle=self.v, symptoms=['brakes', 'noise'], lat=25.3, lng=51.5, driver_name='Sam', driver_phone='1', status='dispatched')
        o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=o, kind='labor', description='Base', quantity=1, unit_price=10, warranty_days=30)
        WorkOrderItem.objects.create(order=o, kind='part', description='Extra', quantity=1, unit_price=5, approval='pending')
        OrderPhoto.objects.create(order=o, image=SimpleUploadedFile('a.png', png(), 'image/png'), stage='before', public=True)
        d = order(self.ws, self.c, self.v, status='delivered')
        WorkOrder.objects.filter(pk=d.pk).update(delivered_at=timezone.now())
        WorkOrderItem.objects.create(order=d, kind='part', description='Pad', quantity=1, unit_price=5, warranty_days=60)
        ServiceRating.objects.create(workshop=self.ws, order=d, stars=4, comment='good')
        Expense.objects.create(workshop=self.ws, category='rent', amount=10, date=timezone.localdate())
        ActivityLog.objects.create(workshop=self.ws, action='x')
        Notification.objects.create(workshop=self.ws, phone='1', text='t', kind='status:ready', order=o)
        urls = [reverse('roadside:list'), reverse('roadside:detail', args=[req.pk]), reverse('notifications'), reverse('expenses'),
                reverse('activity'), reverse('customers:packages'), reverse('inventory:suppliers'), reverse('inventory:po_list'),
                reverse('inventory:po_detail', args=[po.pk]), reverse('inventory:list'), reverse('orders:detail', args=[o.pk]),
                reverse('orders:detail', args=[d.pk]), reverse('reports:overview'), reverse('dashboard'), reverse('workshop_settings'),
                reverse('customers:detail', args=[self.c.pk]), reverse('offline')]
        bad = []
        for u in urls:
            r = self.client.get(u)
            self.assertEqual(r.status_code, 200, u)
            bad += [(u, m) for m in self.leaks(r.content.decode())]
        self.assertEqual(bad, [])

    def test_public_pages_have_no_arabic_in_english(self):
        o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=o, kind='part', description='Extra', quantity=1, unit_price=5, approval='pending')
        OrderPhoto.objects.create(order=o, image=SimpleUploadedFile('a.png', png(), 'image/png'), stage='after', public=True)
        d = order(self.ws, self.c, self.v, status='delivered')
        req = RoadsideRequest.objects.create(workshop=self.ws, vehicle=self.v, symptoms=['overheat'], status='new')
        self.public()
        self.c.language = 'en'
        self.c.save()
        urls = [reverse('sos', args=[self.v.token]), reverse('sos_status', args=[self.v.token, req.token]),
                reverse('track', args=[o.token]), reverse('track', args=[d.token]), reverse('passport', args=[self.v.token])]
        bad = []
        for u in urls:
            r = self.client.get(u)
            self.assertEqual(r.status_code, 200, u)
            bad += [(u, m) for m in self.leaks(r.content.decode())]
        self.assertEqual(bad, [])

    def test_whatsapp_texts_in_english(self):
        self.c.language = 'en'
        self.c.save()
        o = order(self.ws, self.c, self.v, status='in_progress')
        self.client.post(reverse('orders:extra_add', args=[o.pk]), {'kind': 'labor', 'description': 'X', 'quantity': '1', 'unit_price': '5'})
        self.assertNotRegex(Notification.objects.get(kind='extra').text, r'[؀-ۿ]')


# ───────────────────────── grouped side menu ─────────────────────────
class NavGroupTests(Base):
    def groups(self, url='/'):
        html = self.client.get(url).content.decode()
        return re.findall(r'<div class="ngrp( open)?" data-group="(\w+)"', html), html

    def test_owner_sees_six_groups_advisor_four_technician_one(self):
        self.assertEqual([g for _, g in self.groups()[0]], ['ops', 'cust', 'money', 'stock', 'hr', 'admin'])
        self.staff('advisor')
        self.assertEqual([g for _, g in self.groups()[0]], ['ops', 'cust', 'money', 'stock'])
        self.staff('technician', 'tech2')
        self.assertEqual([g for _, g in self.groups()[0]], ['ops'])

    def test_group_with_current_page_is_open_by_default(self):
        for url, expected in (('/orders/', 'ops'), ('/customers/', 'cust'), ('/invoices/', 'money'), (reverse('activity'), 'admin'), ('/inventory/', 'stock'),
                              ('/inventory/movements/', 'stock'), ('/inventory/count/', 'stock'),
                              ('/staff/', 'hr'), ('/staff/technicians/', 'hr'), ('/staff/advances/', 'money'), ('/staff/incentives/', 'money'),
                              ('/staff/payslips/', 'money'), ('/staff/report/', 'money'),
                              (reverse('notifications'), 'cust'), (reverse('expenses'), 'money'), (reverse('roadside:list'), 'ops')):
            opened = [g for o, g in self.groups(url)[0] if o]
            self.assertEqual(opened, [expected], url)

    def test_dashboard_opens_nothing_and_active_link_marked(self):
        self.assertEqual([g for o, g in self.groups('/')[0] if o], [])
        html = self.client.get(reverse('customers:packages')).content.decode()
        self.assertRegex(html, r'class="nav on" href="/customers/packages/"')
        self.assertNotRegex(html, r'class="nav on" href="/customers/"')

    def test_every_menu_destination_still_reachable(self):
        html = self.client.get('/').content.decode()
        for name in ('orders:list', 'orders:bays', 'orders:obd', 'roadside:list', 'customers:list', 'customers:bookings', 'customers:reminders',
                     'customers:packages', 'notifications', 'invoices:list', 'inventory:list', 'reports:overview', 'expenses', 'payroll:home',
                     'finance:home', 'inventory:po_list', 'inventory:suppliers', 'inventory:movements', 'inventory:count', 'inventory:report',
                     'payroll:home', 'payroll:technicians', 'payroll:advances', 'payroll:incentives', 'payroll:payslips', 'payroll:report',
                     'workshop_settings', 'activity'):
            self.assertIn(f'href="{reverse(name)}"', html, name)

    def test_collapsed_group_header_carries_combined_badge(self):
        from apps.customers.models import BookingRequest
        BookingRequest.objects.create(workshop=self.ws, vehicle=self.v, preferred_date=timezone.localdate())
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:set_status', args=[o.pk]), {'status': 'quoted'})  # queues one message
        ctx = self.client.get('/').context
        self.assertEqual(ctx['nav_group_cust'], 2)
        html = self.client.get('/').content.decode()
        self.assertRegex(html, r'data-group="cust">.*?<span class="gcnt">2</span>')

    def test_technician_menu_has_no_staff_links(self):
        self.staff('technician', 'tech3')
        html = self.client.get('/').content.decode()
        for name in ('customers:list', 'invoices:list', 'inventory:list', 'expenses', 'payroll:home', 'payroll:technicians', 'roadside:list', 'notifications'):
            self.assertNotIn(f'href="{reverse(name)}"', html, name)

    def test_menu_script_loaded_and_head_flag_set(self):
        html = self.client.get('/').content.decode()
        self.assertIn('js/navgroups.js', html)
        self.assertIn("classList.add('js-groups')", html)


class OrderFilterTests(Base):
    def test_phone_picker_lists_every_status_with_counts_and_marks_current(self):
        order(self.ws, self.c, self.v, status='ready')
        order(self.ws, self.c, self.v, status='ready')
        order(self.ws, self.c, self.v, status='received')
        html = self.client.get(reverse('orders:list'), {'status': 'ready'}).content.decode()
        picker = re.search(r'<div class="statusfilter">(.*?)</select>', html, re.S).group(1)
        values = re.findall(r'<option value="(\w*)"', picker)
        self.assertEqual(values, ['', 'received', 'quoted', 'approved', 'in_progress', 'ready', 'delivered', 'cancelled'])
        self.assertRegex(picker, r'value="ready" selected>[^<]*\(2\)')
        self.assertRegex(picker, r'value="received" >[^<]*\(1\)')


class AiMessagesAreNonTechnicalTests(Base):
    """End users never see the provider's name, key problems or HTTP codes."""
    LEAKS = ('Claude', 'Anthropic', 'مفتاح', 'API', 'الإعدادات', '401', '500', '529')

    def setUp(self):
        super().setUp()
        self.o = order(self.ws, self.c, self.v)

    def test_pages_without_ai_key_are_clean(self):
        with override_settings(ANTHROPIC_API_KEY=''):
            for url in (reverse('orders:detail', args=[self.o.pk]), reverse('orders:obd')):
                html = self.client.get(url).content.decode()
                body = re.sub(r'<[^>]+>', ' ', re.sub(r'<(script|style|svg)\b.*?</\1>', '', html, flags=re.S))  # visible text only
                for leak in self.LEAKS[:5]:
                    self.assertNotIn(leak, body, (url, leak))
                self.assertIn('غير متاح', body)

    def test_pages_with_ai_key_do_not_name_the_provider(self):
        with override_settings(ANTHROPIC_API_KEY='k'):
            for url in (reverse('orders:detail', args=[self.o.pk]), reverse('orders:obd')):
                body = re.sub(r'<[^>]+>', ' ', re.sub(r'<(script|style|svg)\b.*?</\1>', '', self.client.get(url).content.decode(), flags=re.S))
                self.assertNotIn('Claude', body, url)

    def test_provider_errors_become_plain_messages_and_are_logged(self):
        import anthropic
        from apps.workorders import ai

        def failing(exc):
            class C:
                class messages:
                    @staticmethod
                    def create(**kw):
                        raise exc
            return C

        class Resp:  # the bits of an HTTP response the SDK's exceptions read
            def __init__(self, code):
                self.status_code, self.headers, self.request = code, {}, None

        cases = [anthropic.AuthenticationError('bad key', response=Resp(401), body=None),
                 anthropic.InternalServerError('boom', response=Resp(500), body=None)]
        for exc in cases:
            with self.assertLogs('apps.workorders.ai', level='ERROR'):
                with self.assertRaises(ai.DiagnosisError) as cm:
                    ai._ask('x', 'sys', client=failing(exc))
            for leak in self.LEAKS:
                self.assertNotIn(leak, str(cm.exception), leak)

    def test_diagnose_view_shows_the_plain_message(self):
        with override_settings(ANTHROPIC_API_KEY=''):
            r = self.client.post(reverse('orders:diagnose', args=[self.o.pk]), follow=True)
        self.assertContains(r, 'تواصل مع بنان')


class CompactRailTests(Base):
    """Laptop rail: the icon list scrolls, the footer stays reachable, tooltips don't depend on an unclipped container."""
    def test_css_and_js_guards(self):
        from django.conf import settings
        css = (settings.BASE_DIR / 'static' / 'css' / 'night.css').read_text(encoding='utf8')
        self.assertIn('.rail{min-height:0;overflow-y:auto;overflow-x:hidden}', css)
        self.assertIn('.side-foot{flex:none}', css)
        self.assertIn('max-height:860px', css)
        js = (settings.BASE_DIR / 'static' / 'js' / 'navgroups.js').read_text(encoding='utf8')
        self.assertIn("navtip", js)
        self.assertIn('data-tip', js)

    def test_every_rail_link_has_a_tooltip_label_and_logout_is_in_the_footer(self):
        html = self.client.get('/').content.decode()
        rail = re.search(r'<nav class="rail">(.*?)</nav>', html, re.S).group(1)
        links = re.findall(r'<a class="nav[^"]*" href="[^"]+"([^>]*)>', rail)
        self.assertTrue(links)
        self.assertTrue(all('data-tip="' in l for l in links))
        self.assertRegex(html, r'(?s)<div class="side-foot">.*?class="logout-form"')


class PhoneDirectionTests(Base):
    """A phone number inside right-to-left text must keep its '+' in front."""
    def test_filter_isolates_and_handles_empty(self):
        from apps.core.templatetags.bidi import ltr_isolate
        self.assertEqual(ltr_isolate('+97455512345'), '⁦+97455512345⁩')
        self.assertEqual((ltr_isolate(''), ltr_isolate(None)), ('', ''))

    def test_customer_picker_on_packages_page_isolates_the_phone(self):
        Customer.objects.filter(pk=self.c.pk).update(phone='+97467382745')
        for lang in ('ar', 'en'):
            self.client.post(reverse('set_language'), {'language': lang, 'next': '/'})
            html = self.client.get(reverse('customers:packages')).content.decode()
            self.assertIn('— ⁦+97467382745⁩</option>', html, lang)

    def test_global_search_results_isolate_the_phone(self):
        Customer.objects.filter(pk=self.c.pk).update(phone='+97467382745')
        data = self.client.get(reverse('search'), {'q': 'John'}).json()
        subs = [i['sub'] for g in data['groups'] for i in g['items']]
        self.assertIn('⁦+97467382745⁩', subs)

    def test_no_bare_phone_in_visible_text_of_main_pages(self):
        """Every place a phone shows as text carries its own direction (bdi / dir=ltr / isolate)."""
        Customer.objects.filter(pk=self.c.pk).update(phone='+97467382745')
        o = order(self.ws, self.c, self.v)
        for url in (reverse('customers:list'), reverse('customers:detail', args=[self.c.pk]), reverse('orders:detail', args=[o.pk]),
                    reverse('customers:reminders'), reverse('customers:bookings'), reverse('customers:packages')):
            html = self.client.get(url).content.decode()
            for m in re.finditer(r'\+97467382745', html):
                before = html[max(0, m.start() - 120):m.start()]
                ok = ('<bdi dir="ltr">' in before or '⁦' in before[-3:] or 'value="' in before[-12:] or 'href=' in before[-30:]
                      or 'dir="ltr"' in before[-60:] or 'text=' in before[-12:] or 'wa.me/' in before[-30:])
                self.assertTrue(ok, (url, before[-80:]))


class RailGroupsAndLogoTests(Base):
    def test_logo_is_only_the_name(self):
        html = self.client.get('/').content.decode()
        lock = re.search(r'<span class="lockup">(.*?)</span>', html, re.S).group(1)
        self.assertEqual(lock.strip(), '<b>بنان أوتو</b>')
        self.assertNotIn('<small>Banan Auto</small>', html)

    def test_each_group_carries_a_flyout_title_matching_its_header(self):
        html = self.client.get('/').content.decode()
        groups = re.findall(r'<div class="ngrp[^"]*" data-group="(\w+)">(.*?)<div class="ngb"><div class="ngt">(.*?)</div>', html, re.S)
        self.assertEqual([g for g, _, _ in groups], ['ops', 'cust', 'money', 'stock', 'hr', 'admin'])
        for gid, header, title in groups:
            self.assertIn(f'<span class="lbl">{title}</span>', header, gid)

    def test_rail_flyout_assets(self):
        from django.conf import settings
        js = (settings.BASE_DIR / 'static' / 'js' / 'navgroups.js').read_text(encoding='utf8')
        for needle in ("'ngfly'", "'Escape'", 'has-active', 'document.body.appendChild(ngb)', 'stopImmediatePropagation'):
            self.assertIn(needle, js, needle)
        css = (settings.BASE_DIR / 'static' / 'css' / 'night.css').read_text(encoding='utf8')
        for needle in ('.ngb.ngfly{', 'html:not(.side-pinned) .ngb{display:none}', '.ngrp.has-active>.ngh'):
            self.assertIn(needle, css, needle)


class QuoteTotalBoxTests(Base):
    def setUp(self):
        super().setUp()
        self.o = order(self.ws, self.c, self.v, status='in_progress')
        WorkOrderItem.objects.create(order=self.o, kind='labor', description='Base', quantity=2, unit_price=50)
        self.url = reverse('orders:detail', args=[self.o.pk])

    def test_plain_order_shows_a_single_grand_total_row(self):
        html = self.client.get(self.url).content.decode()
        box = html[html.index('class="totalbox"'):]
        box = box[:box.index('</div></div>') + 12] if '</div></div>' in box else box
        self.assertIn('class="trow grand"', box)
        self.assertNotIn('trow sub', box.split('class="trow grand"')[0])
        self.assertEqual(self.client.get(self.url).context['pending_total'], Decimal('0'))

    def test_pending_and_declined_are_listed_separately_and_not_in_the_grand_total(self):
        WorkOrderItem.objects.create(order=self.o, kind='part', description='Pending', quantity=1, unit_price=30, approval='pending')
        WorkOrderItem.objects.create(order=self.o, kind='part', description='Declined', quantity=1, unit_price=20, approval='declined')
        r = self.client.get(self.url)
        self.assertEqual((r.context['pending_total'], r.context['declined_total'], r.context['order'].total), (Decimal('30'), Decimal('20'), Decimal('100')))
        html = r.content.decode()
        box = html[html.index('class="totalbox"'):]
        self.assertIn('trow sub warn', box)
        self.assertRegex(box, r'(?s)trow grand.*?class="total">100<u>')

    def test_line_shows_quantity_times_price_and_a_separate_line_total(self):
        html = self.client.get(self.url).content.decode()
        self.assertRegex(html, r'(?s)class="ir-calc muted"[^>]*><bdi dir="ltr">2 × 50</bdi></span><b class="ir-tot">100</b>')

    def test_item_forms_have_placeholders_and_grid_class(self):
        html = self.client.get(self.url).content.decode()
        self.assertEqual(html.count('inline itemform'), 1)  # extra form only appears once the order is approved: here the plain one is locked
        self.assertContains(self.client.get(self.url), 'placeholder="الكمية"')

    def test_empty_warranty_box_means_zero(self):
        o = order(self.ws, self.c, self.v)
        self.client.post(reverse('orders:item_add', args=[o.pk]), {'kind': 'labor', 'description': 'W', 'quantity': '1', 'unit_price': '5', 'warranty_days': ''})
        self.assertEqual(o.items.get().warranty_days, 0)
        self.assertNotContains(self.client.get(reverse('orders:detail', args=[o.pk])), 'name="warranty_days" value="0"')


class PhotoFormLayoutTests(Base):
    def test_photo_form_has_its_own_layout_class_and_every_control(self):
        o = order(self.ws, self.c, self.v, status='in_progress')
        html = self.client.get(reverse('orders:detail', args=[o.pk])).content.decode()
        form = re.search(r'<form[^>]*class="inline photoform"[^>]*>(.*?)</form>', html, re.S).group(1)
        for name in ('image', 'note', 'stage', 'public'):
            self.assertIn(f'name="{name}"', form, name)
        self.assertEqual(len(re.findall(r'<button', form)), 1)


class StickerAndControlsTests(Base):
    def test_sticker_carries_the_workshop_identity_not_the_platform_brand(self):
        html = self.client.get(reverse('customers:sticker', args=[self.v.pk])).content.decode()
        self.assertNotIn('wordmark', html)
        self.assertNotIn('Banan Information', html)
        self.assertIn(self.ws.name, html)
        self.assertIn('card stk', html)  # light printed label with the plate fitted inside

    def test_sticker_uses_the_workshop_logo_when_uploaded(self):
        self.ws.logo.save('logo.png', SimpleUploadedFile('logo.png', png(), 'image/png'))
        html = self.client.get(reverse('customers:sticker', args=[self.v.pk])).content.decode()
        self.assertIn('/media/workshops/logos/', html)
        self.assertNotIn('wordmark', html)

    def test_control_height_rules_ship(self):
        from django.conf import settings
        css = (settings.BASE_DIR / 'static' / 'css' / 'night.css').read_text(encoding='utf8')
        for needle in ('--ctl-h:48px', '--ctl-sm:38px', 'main.page :where(input:not(', 'main.page .inline>form{flex:none}',
                       'main.page :is(form,div):has(>.btn.sm)>', '.stk .plate.lg{font-size:15px}'):
            self.assertIn(needle, css, needle)


class HeaderAndCustomerLayoutTests(Base):
    def test_plate_headers_share_one_component(self):
        o = order(self.ws, self.c, self.v)
        req = RoadsideRequest.objects.create(workshop=self.ws, vehicle=self.v, symptoms=['noise'])
        for url in (reverse('orders:detail', args=[o.pk]), reverse('customers:vehicle_detail', args=[self.v.pk]),
                    reverse('roadside:detail', args=[req.pk])):
            html = self.client.get(url).content.decode()
            self.assertIn('class="pagehead ohead"', html, url)
            self.assertRegex(html, r'(?s)class="ohead-id">.*?<span class="plate.*?class="ohead-t"><h1>', url)

    def test_stepper_footer_has_hint_and_cancel_on_one_row(self):
        o = order(self.ws, self.c, self.v)
        html = self.client.get(reverse('orders:detail', args=[o.pk])).content.decode()
        self.assertRegex(html, r'(?s)class="stepfoot muted">.*?<form[^>]*>.*?name="status" value="cancelled"')

    def test_customer_page_lists_vehicles_as_rows_with_three_actions_and_next_service(self):
        Vehicle.objects.filter(pk=self.v.pk).update(next_service_date=timezone.localdate() - timedelta(days=3))
        html = self.client.get(reverse('customers:detail', args=[self.c.pk])).content.decode()
        row = re.search(r'(?s)<article class="vrow">(.*?)</article>', html).group(1)
        self.assertEqual(len(re.findall(r'class="btn sm', row)), 3)
        self.assertIn('class="late"', row)  # overdue service is flagged
        self.assertIn('class="vname"', row)
        self.assertNotIn('Camry', row.split('class="vname">')[0])
        Vehicle.objects.filter(pk=self.v.pk).update(year=2020, color='Red')
        row2 = re.search(r'(?s)<article class="vrow">(.*?)</article>', self.client.get(reverse('customers:detail', args=[self.c.pk])).content.decode()).group(1)
        self.assertNotIn('2020', row2)   # year and colour live on the car's own page
        self.assertNotIn('Red', row2)
        self.assertIn('class="custgrid"', html)

    def test_type_scale_rules_ship(self):
        from django.conf import settings
        css = (settings.BASE_DIR / 'static' / 'css' / 'night.css').read_text(encoding='utf8')
        for needle in ('.pagehead h1{font-size:1.45rem', '.ohead-t h1{font-size:1.35rem', '.pagehead.ohead{align-items:center}'):
            self.assertIn(needle, css, needle)


class RoadsideMapTests(Base):
    """The customer places the pin on a map; the workshop sees it on a map."""

    def post(self, **extra):
        data = {'symptoms': ['flat_tire'], 'lat': '25.285400', 'lng': '51.531000', 'accuracy': '40', 'phone': '55512345'}
        data.update(extra)
        self.public()
        self.client.post(reverse('sos', args=[self.v.token]), data)
        from apps.roadside.models import RoadsideRequest
        return RoadsideRequest.objects.latest('id')

    def test_gps_fix_keeps_its_accuracy_and_is_not_marked_manual(self):
        r = self.post()
        self.assertEqual((r.accuracy, r.location_manual), (40, False))

    def test_pin_placed_by_hand_is_marked_and_has_no_accuracy(self):
        r = self.post(manual='1')
        self.assertEqual((r.accuracy, r.location_manual, round(r.lat, 4)), (None, True, 25.2854))

    def test_manual_flag_without_a_position_is_ignored(self):
        r = self.post(manual='1', lat='', lng='')
        self.assertEqual((r.has_location, r.location_manual), (False, False))
        r = self.post(manual='1', lat='25.2', lng='')                 # a half position is dropped, and with it the flag
        self.assertEqual((r.has_location, r.location_manual), (False, False))

    def test_customer_page_loads_the_map_and_centres_on_the_workshops_country(self):
        self.public()
        page = self.client.get(reverse('sos', args=[self.v.token]))
        self.assertContains(page, 'vendor/leaflet/leaflet.js')
        self.assertContains(page, 'id="sosMap"')
        self.assertEqual(page.context['map_center'], [25.2854, 51.531, 10])
        self.ws.timezone = 'Asia/Riyadh'
        self.ws.save()
        self.assertEqual(self.client.get(reverse('sos', args=[self.v.token])).context['map_center'][:2], [24.7136, 46.6753])
        self.ws.timezone = 'Mars/Base'
        self.ws.save()
        self.assertEqual(self.client.get(reverse('sos', args=[self.v.token])).context['map_center'][:2], [25.2854, 51.531])

    def test_a_pin_survives_a_form_error(self):
        self.public()
        r = self.client.post(reverse('sos', args=[self.v.token]), {'lat': '25.3', 'lng': '51.5', 'manual': '1'})   # no symptom, no note
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'value="25.3"')
        self.assertContains(r, 'name="manual" id="f_man" value="1"')

    def test_status_page_shows_the_map_only_when_there_is_a_position(self):
        r = self.post()
        page = self.client.get(reverse('sos_status', args=[self.v.token, r.token]))
        self.assertContains(page, 'id="statusMap"')
        self.assertEqual(page.context['pin'], {'lat': 25.2854, 'lng': 51.531, 'acc': 40})
        r2 = self.post(lat='', lng='', accuracy='')
        self.assertNotContains(self.client.get(reverse('sos_status', args=[self.v.token, r2.token])), 'statusMap')

    def test_staff_request_page_has_map_waze_and_the_source_of_the_pin(self):
        r = self.post(manual='1')
        self.client.login(username='o_A', password='pass123')
        page = self.client.get(reverse('roadside:detail', args=[r.pk]))
        self.assertContains(page, 'id="reqMap"')
        self.assertContains(page, 'https://waze.com/ul?ll=25.285400,51.531000&amp;navigate=yes')
        self.assertContains(page, 'حدّده العميل على الخريطة')
        r2 = self.post()                                              # posting as the customer logs the staff member out
        self.client.login(username='o_A', password='pass123')
        self.assertContains(self.client.get(reverse('roadside:detail', args=[r2.pk])), 'من GPS الهاتف')

    def test_staff_board_lists_only_open_requests_with_a_position(self):
        open_r = self.post()
        closed = self.post()
        closed.status = 'closed'
        closed.save()
        self.post(lat='', lng='', accuracy='')
        self.client.login(username='o_A', password='pass123')
        page = self.client.get(reverse('roadside:list'))
        board = page.context['board']
        self.assertEqual([b['url'] for b in board], [reverse('roadside:detail', args=[open_r.pk])])
        self.assertEqual(board[0]['color'], '#ff5a4d')
        self.assertContains(page, 'id="boardMap"')

    def test_other_workshops_requests_are_never_on_my_map(self):
        self.post()
        ws2, owner2, c2, v2 = shop('B')
        self.client.login(username='o_B', password='pass123')
        page = self.client.get(reverse('roadside:list'))
        self.assertEqual(page.context['board'], [])
        self.assertNotContains(page, 'boardMap')


# ───────────────────────── the customer's language ─────────────────────────
class CustomerLanguageTests(Base):
    def test_customer_pages_are_arabic_by_default_whatever_the_phone_or_staff_language(self):
        o = order(self.ws, self.c, self.v, status='quoted')
        self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})   # staff in English
        r = self.client.get(reverse('track', args=[o.token]), HTTP_ACCEPT_LANGUAGE='en-US,en')
        self.assertContains(r, 'حالة سيارتك')
        self.assertContains(r, 'class="cust-lang"')
        self.assertEqual(r['Content-Language'], 'ar')

    def test_switch_on_the_link_is_remembered_for_that_link(self):
        o = order(self.ws, self.c, self.v, status='quoted')
        url = reverse('track', args=[o.token])
        r = self.client.get(url + '?lang=en')
        self.assertRedirects(r, url, fetch_redirect_response=False)
        self.assertEqual(self.client.get(url)['Content-Language'], 'en')
        self.assertEqual(self.client.get(url + '?lang=ar', follow=True).context['request'].LANGUAGE_CODE, 'ar')

    def test_saved_language_picks_the_page_and_the_whatsapp_text(self):
        self.c.language = 'en'
        self.c.save()
        o = order(self.ws, self.c, self.v, status='received')
        self.assertEqual(self.client.get(reverse('track', args=[o.token]))['Content-Language'], 'en')
        r = self.client.get(reverse('orders:detail', args=[o.pk]))   # staff page stays Arabic, the prefilled message is English
        self.assertNotRegex(r.context['wa_status_text'], r'[؀-ۿ]')
        self.assertContains(r, 'العميل')

    def test_customer_form_saves_the_language(self):
        self.client.post(reverse('customers:customer_edit', args=[self.c.pk]), {'name': self.c.name, 'phone': self.c.phone, 'language': 'en'})
        self.c.refresh_from_db()
        self.assertEqual(self.c.language, 'en')


# ───────────────────────── alerts (the bell) ─────────────────────────
class AlertTests(Base):
    def setUp(self):
        super().setUp()
        from apps.accounts.models import User
        self.tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician', first_name='Mustafa')
        self.o = order(self.ws, self.c, self.v, status='approved')
        OrderTechnician.objects.create(order=self.o, user=self.tech)

    def test_technician_note_alerts_the_office_and_opening_the_order_reads_it(self):
        from apps.core.models import Alert
        self.client.login(username='tech', password='pass123')
        self.client.post(reverse('orders:note_add', args=[self.o.pk]), {'text': 'oil leak'})
        self.assertFalse(Alert.objects.filter(user=self.tech).exists())
        self.client.login(username=self.owner.username, password='pass123')
        d = self.client.get(reverse('alerts_api')).json()
        self.assertEqual(d['unread'], 1)
        self.assertEqual(d['items'][0]['text'], 'oil leak')
        self.assertIn('Mustafa', d['items'][0]['title'])
        self.assertContains(self.client.get('/'), 'class="alm-n">1<')
        r = self.client.get(reverse('alert_open', args=[d['items'][0]['id']]))
        self.assertRedirects(r, reverse('orders:detail', args=[self.o.pk]) + '#notes', fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('alerts_api')).json()['unread'], 0)

    def test_office_note_alerts_the_technician_only(self):
        from apps.core.models import Alert
        self.client.post(reverse('orders:note_add', args=[self.o.pk]), {'text': 'check brakes too'})
        self.assertEqual(list(Alert.objects.values_list('user__username', flat=True)), ['tech'])
        self.client.login(username='tech', password='pass123')
        self.client.post(reverse('alerts_read_all'))
        self.assertEqual(self.client.get(reverse('alerts_api')).json()['unread'], 0)
        self.assertEqual(self.client.get(reverse('alerts')).status_code, 200)

    def test_alerts_stay_in_their_workshop(self):
        from apps.core.models import Alert
        self.client.post(reverse('orders:note_add', args=[self.o.pk]), {'text': 'x'})
        a = Alert.objects.get()
        shop('B')
        self.client.login(username='o_B', password='pass123')
        self.assertEqual(self.client.get(reverse('alert_open', args=[a.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('alerts_api')).json()['unread'], 0)
