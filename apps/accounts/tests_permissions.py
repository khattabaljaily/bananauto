"""Per-user permissions: every route is classified and enforced, no page offers what it would refuse, and the actions
that live inside one page are checked one by one."""
import re
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, resolve, reverse, Resolver404
from django.utils import timezone

from apps.accounts import perms
from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.models import ActivityLog, Alert
from apps.core.uploads import private_root
from apps.customers.models import BookingRequest, PackagePurchase, ServicePackage
from apps.finance.services import default_cashbox
from apps.inventory.models import Part, PurchaseLine, PurchaseOrder, Supplier
from apps.payroll.models import Employee
from apps.roadside.models import RoadsideRequest, ValetRequest
from apps.workorders.models import (Bay, InsuranceClaim, OrderPhoto, OrderTechnician, Signature, WorkOrder,
                                   WorkOrderItem)
from apps.workorders.tests import make_shop

# no sign-in, or not a workshop page
PUBLIC = {'verify_invoice', 'passport', 'track', 'sos', 'sos_status', 'valet', 'valet_status', 'claim_public',
          'workshop_page', 'set_language', 'login', 'logout', 'register', 'password_reset', 'password_reset_done',
          'password_reset_confirm', 'password_reset_complete', 'manifest', 'sw', 'offline', 'quote',
          'signature_image'}      # checks the user or the customer link itself: see UploadTests
# reachable while the subscription is locked, so they check the sign-in themselves
SELF_CHECKED = {'subscription', 'support', 'support_new', 'support_ticket', 'support_close', 'news'}


def routes(patterns=None, namespace=''):
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            if str(p.pattern).startswith(('admin', 'platform/')):
                continue
            yield from routes(p.url_patterns, namespace + (p.namespace + ':' if p.namespace else ''))
        elif isinstance(p, URLPattern) and p.name:
            yield namespace + p.name, p


class Shop(TestCase):
    def setUp(self):
        self.ws, self.owner, self.c, self.v = make_shop('A')
        today = timezone.localdate()
        self.box = default_cashbox(self.ws.pk, 'cash')
        self.box.opening_balance = 5000
        self.box.save()
        self.tech = User.objects.create_user('tech', password='pass123', workshop=self.ws, role='technician')
        self.desk = User.objects.create_user('desk', password='pass123', workshop=self.ws, role='advisor', workshop_perms=[])
        self.supplier = Supplier.objects.create(workshop=self.ws, name='Sup', phone='55000000')
        self.part = Part.objects.create(workshop=self.ws, name='Filter', quantity=10, cost=Decimal('37.5'), price=80)
        self.order = self.make_order('received')
        OrderTechnician.objects.create(order=self.order, user=self.tech)
        self.billed = self.make_order('delivered')
        self.invoice = Invoice.objects.create(workshop=self.ws, order=self.billed)
        Payment.objects.create(invoice=self.invoice, amount=100, method='cash', cashbox=self.box)
        self.po = PurchaseOrder.objects.create(workshop=self.ws, supplier=self.supplier)
        PurchaseLine.objects.create(po=self.po, part=self.part, quantity=2, unit_cost=Decimal('37.5'))
        self.employee = Employee.objects.create(workshop=self.ws, name='Emp', rate=3000, user=self.desk)
        self.package = ServicePackage.objects.create(workshop=self.ws, name='Pack', price=300, sessions=3)
        PackagePurchase.objects.create(workshop=self.ws, customer=self.c, package=self.package, remaining=3,
                                       price_paid=300, expires_on=today + timedelta(days=90))
        Bay.objects.create(workshop=self.ws, name='B1')
        self.claim = InsuranceClaim.objects.create(workshop=self.ws, order=self.order, insurer='Ins')
        self.sos = RoadsideRequest.objects.create(workshop=self.ws, vehicle=self.v)
        self.valet = ValetRequest.objects.create(workshop=self.ws, vehicle=self.v, preferred_at=timezone.now())
        BookingRequest.objects.create(workshop=self.ws, vehicle=self.v, preferred_date=today)

    def make_order(self, status):
        o = WorkOrder.objects.create(workshop=self.ws, customer=self.c, vehicle=self.v, complaint='x', status=status)
        WorkOrderItem.objects.create(order=o, kind='part', part=self.part, description='Filter', quantity=1,
                                     unit_price=80)
        return o

    def grant(self, *keys, user=None):
        user = user or self.desk
        user.workshop_perms = perms.clean_grant(self.owner, keys)
        user.save()
        self.client.force_login(user)
        return user

    def post(self, name, /, *args, **data):
        return self.client.post(reverse(name, args=args), data)

    def objects_for(self, name):
        """The arguments that make a route point at something real."""
        by_name = {
            'customers:detail': [self.c.pk], 'customers:customer_edit': [self.c.pk],
            'customers:customer_delete': [self.c.pk], 'customers:vehicle_create': [self.c.pk],
            'customers:vehicle_detail': [self.v.pk], 'customers:vehicle_edit': [self.v.pk],
            'customers:vehicle_delete': [self.v.pk], 'customers:sticker': [self.v.pk],
            'orders:claim': [self.claim.pk], 'orders:claim_print': [self.claim.pk],
            'orders:claim_new': [self.billed.pk], 'orders:inspect': [self.order.pk, 'in'],
            'orders:sign': [self.order.pk, 'in'], 'orders:detail': [self.order.pk],
            'roadside:detail': [self.sos.pk], 'roadside:valet_detail': [self.valet.pk],
            'invoices:detail': [self.invoice.pk], 'invoices:print': [self.invoice.pk],
            'invoices:edit': [self.invoice.pk], 'finance:cashbox': [self.box.pk],
            'finance:customer': [self.c.pk], 'finance:supplier': [self.supplier.pk],
            'finance:employee': [self.employee.pk], 'inventory:edit': [self.part.pk],
            'inventory:history': [self.part.pk], 'inventory:supplier_edit': [self.supplier.pk],
            'inventory:po_detail': [self.po.pk], 'payroll:employee_edit': [self.employee.pk],
        }
        return by_name.get(name, [])

    def pages(self, user):
        """Every screen ``user`` may open, as (url, response)."""
        office = user.role != 'technician'      # a technician only reaches the orders assigned to them
        urls = [reverse('orders:detail', args=[self.billed.pk])] if office and perms.may_open(user, 'orders:detail') else []
        for name, pattern in routes():
            if name in PUBLIC or not perms.may_open(user, name):
                continue
            args = self.objects_for(name)
            if pattern.pattern.converters and len(args) != len(pattern.pattern.converters):
                continue
            urls.append(reverse(name, args=args))
        for url in urls:
            response = self.client.get(url)
            if response.status_code == 405:       # a form target, not a screen
                continue
            yield url, response


class RegistryTests(TestCase):
    def test_every_workshop_route_is_classified(self):
        names = {n for n, _p in routes()} - PUBLIC - {'login_as_return'}
        names = {n for n in names if not n.startswith('platform:')}
        self.assertEqual(sorted(names - set(perms.ROUTES)), [])
        self.assertEqual(sorted(set(perms.ROUTES) - names), [])

    def test_every_classified_route_is_enforced(self):
        loose = [n for n, p in routes() if n in perms.ROUTES and n not in SELF_CHECKED
                 and not getattr(p.callback, 'workshop_view', False)]
        self.assertEqual(loose, [])

    def test_keys_match(self):
        used = {k for need in perms.ROUTES.values() for k in ((need,) if isinstance(need, str) else need)}
        used -= {perms.OPEN, perms.OWNER_ONLY, perms.TECH_ONLY}
        self.assertEqual(sorted(used - set(perms.ALL_KEYS)), [])
        self.assertEqual(sorted(set(perms.ALL_KEYS) - used - set(perms.ACTION_ONLY)), [])


class RouteTests(Shop):
    def test_without_permissions_every_guarded_route_is_refused(self):
        self.grant()
        for name, pattern in routes():
            need = perms.ROUTES.get(name)
            if need in (None, perms.OPEN):
                continue
            args = self.objects_for(name) or [999999 if 'int' in type(c).__name__.lower() else 'in'
                                              for c in pattern.pattern.converters.values()]
            url = reverse(name, args=args)
            for method in (self.client.get, self.client.post):
                self.assertEqual(method(url).status_code, 403, f'{method.__name__} {name}')

    def test_owner_opens_every_screen(self):
        self.client.force_login(self.owner)
        for url, response in self.pages(self.owner):
            self.assertIn(response.status_code, (200, 302), url)


LINK = re.compile(r'<(?:a|form)\b[^>]*?\s(?:href|action)="(/[^"#?]*)')


class NoDeadEndTests(Shop):
    """With one permission at a time: every screen opens, and nothing on it leads somewhere that would be refused."""

    def check_user(self, user, label, problems):
        for url, response in self.pages(user):
            if response.status_code not in (200, 302):
                problems.add(f'{label}: {url} -> {response.status_code}')
                continue
            if response.status_code != 200 or 'html' not in response.get('Content-Type', ''):
                continue
            for link in LINK.findall(response.content.decode()):
                try:
                    match = resolve(link)
                except Resolver404:
                    continue
                name = match.view_name
                if name in perms.ROUTES and not perms.may_open(user, name):
                    problems.add(f'{url} offers {name}  [{label}]')

    def test_one_permission_at_a_time(self):
        problems = set()
        for key in (None,) + perms.ALL_KEYS:
            user = self.grant(*([key] if key else []))
            self.check_user(user, key or 'nothing', problems)
        unique = {p.split('  [')[0]: p for p in sorted(problems)}
        self.assertEqual(sorted(unique.values()), [])

    def test_everything_but_one(self):
        problems = set()
        for key in perms.ALL_KEYS:
            if not key.endswith('.view'):
                user = self.grant(*[k for k in perms.ALL_KEYS if k != key])
                self.check_user(user, 'all but ' + key, problems)
        unique = {p.split('  [')[0]: p for p in sorted(problems)}
        self.assertEqual(sorted(unique.values()), [])

    def test_technician(self):
        problems = set()
        self.client.force_login(self.tech)
        self.check_user(self.tech, 'technician', problems)
        self.assertEqual(sorted(problems), [])


class StatusActionTests(Shop):
    def move(self, order, new, **data):
        self.post('orders:set_status', order.pk, status=new, **data)
        order.refresh_from_db()
        return order.status

    def test_each_move_needs_its_own_key(self):
        self.grant('orders.view', 'orders.status')
        self.assertEqual(self.move(self.order, 'approved'), 'received')
        self.assertEqual(self.move(self.order, 'cancelled'), 'received')
        self.assertEqual(self.move(self.order, 'quoted'), 'quoted')
        self.grant('orders.view', 'orders.approve')
        self.assertEqual(self.move(self.order, 'approved'), 'approved')
        self.assertEqual(self.move(self.order, 'in_progress'), 'approved')
        self.assertEqual(self.move(self.order, 'delivered'), 'approved')
        self.grant('orders.view', 'orders.deliver')
        self.assertEqual(self.move(self.order, 'delivered'), 'delivered')

    def test_cancelling_a_billed_order(self):
        Payment.objects.all().delete()
        self.grant('orders.view', 'orders.cancel')
        self.assertEqual(self.move(self.billed, 'cancelled', reason='wrong'), 'delivered')
        self.grant('orders.view', 'orders.cancel_billed')
        self.assertEqual(self.move(self.billed, 'cancelled', reason='wrong'), 'cancelled')

    def test_putting_a_car_on_a_bay_does_not_start_work_without_the_status_key(self):
        self.order.status = 'approved'
        self.order.save()
        self.grant('bays.manage')
        self.post('orders:bay_assign', order=self.order.pk, bay=Bay.objects.get().pk)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'approved')


class InsidePageTests(Shop):
    def test_prices_need_the_price_key(self):
        self.grant('orders.items')
        self.post('orders:item_add', self.order.pk, kind='labor', description='Free hand', quantity=1, unit_price=5)
        self.assertFalse(self.order.items.filter(description='Free hand').exists())
        self.post('orders:item_add', self.order.pk, kind='part', part=self.part.pk, quantity=1, unit_price=1)
        self.assertEqual(self.order.items.order_by('-pk').first().unit_price, 80)
        self.grant('orders.items', 'orders.item_price')
        self.post('orders:item_add', self.order.pk, kind='labor', description='Free hand', quantity=1, unit_price=5)
        self.assertTrue(self.order.items.filter(description='Free hand', unit_price=5).exists())

    def test_assigning_on_the_new_order_form(self):
        data = dict(vehicle=self.v.pk, complaint='new one', technicians=[self.tech.pk])
        self.grant('orders.create')
        self.post('orders:create', **data)
        self.assertEqual(WorkOrder.objects.get(complaint='new one').assignments.count(), 0)

    def test_purchase_order_receive_is_separate(self):
        self.grant('po.manage')
        self.assertEqual(self.post('inventory:po_update', self.po.pk, action='receive').status_code, 403)
        self.grant('po.receive')
        self.assertEqual(self.post('inventory:po_update', self.po.pk, action='cancel').status_code, 403)
        self.post('inventory:po_update', self.po.pk, action='receive')
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 12)

    def test_stock_movement_kinds(self):
        self.grant('stock.damage')
        r = self.post('inventory:move', kind='purchase', part=self.part.pk, quantity=1, unit_cost=1, cashbox=self.box.pk)
        self.assertEqual(r.status_code, 403)
        self.post('inventory:move', kind='damage', part=self.part.pk, quantity=1)
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 9)

    def test_part_cost_price_and_opening_quantity(self):
        self.grant('parts.edit')
        self.post('inventory:edit', self.part.pk, name='Filter', unit=self.part.unit, min_quantity=1, cost=1, price=1)
        self.part.refresh_from_db()
        self.assertEqual((self.part.cost, self.part.price), (Decimal('37.5'), Decimal('80')))
        self.grant('parts.add')
        self.post('inventory:create', name='New', unit=self.part.unit, min_quantity=0, quantity=50, cost=9, price=9)
        new = Part.objects.get(name='New')
        self.assertEqual((new.quantity, new.cost, new.price), (0, 0, 0))

    def test_adding_on_a_viewing_page(self):
        for name, view in (('expenses', 'expenses.view'), ('payroll:advances', 'advances.view'),
                           ('payroll:incentives', 'incentives.view'), ('customers:packages', 'packages.view')):
            self.grant(view)
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
            self.assertEqual(self.post(name, name='x').status_code, 403, name)

    def test_package_price(self):
        self.grant('packages.sell')
        self.post('customers:package_sell', package=self.package.pk, customer=self.c.pk, price=1)
        self.assertEqual(PackagePurchase.objects.order_by('-pk').first().price_paid, 300)

    def test_cost_is_hidden(self):
        self.grant('parts.view', 'po.view', 'stock.view', 'stock.report', 'stock.purchase')
        for name, args in (('inventory:list', []), ('inventory:history', [self.part.pk]), ('inventory:report', []),
                           ('inventory:po_detail', [self.po.pk]), ('inventory:po_list', []), ('inventory:move', [])):
            self.assertNotContains(self.client.get(reverse(name, args=args)), '37.5', msg_prefix=name)

    def test_search_and_dashboard_follow_permissions(self):
        self.grant()
        self.assertEqual(self.client.get(reverse('search'), {'q': self.c.name}).json()['groups'], [])
        page = self.client.get(reverse('dashboard'))
        self.assertIsNone(page.context['paid_today'])
        self.assertIsNone(page.context['receivable'])
        self.assertIsNone(page.context['chart'])

    def test_prices_are_hidden_on_the_order_page(self):
        self.grant('orders.view')
        self.assertNotContains(self.client.get(reverse('orders:detail', args=[self.order.pk])), 'class="ir-tot"')

    def test_technician_notes_alert_only_those_who_see_orders(self):
        self.client.force_login(self.tech)
        self.post('orders:note_add', self.order.pk, text='hello')
        self.assertFalse(Alert.objects.filter(user=self.desk).exists())
        self.assertTrue(Alert.objects.filter(user=self.owner).exists())


class AccountTests(Shop):
    def setUp(self):
        super().setUp()
        self.helper = User.objects.create_user('helper', password='pass123', workshop=self.ws, role='admin',
                                               workshop_perms=[])
        self.grant('users.manage', 'customers.view', 'invoices.view', 'staff.edit', 'staff.view', user=self.helper)

    def save(self, target, *keys, level='advisor'):
        return self.client.post(reverse('permissions'), {'u': target.pk, 'perm': list(keys), 'level': level})

    def test_grants_only_what_they_hold(self):
        self.save(self.desk, 'customers.view', 'finance.view', 'invoices.pay', 'nonsense')
        self.desk.refresh_from_db()
        self.assertEqual(set(self.desk.workshop_perms), {'customers.view'})

    def test_every_change_is_written_to_the_activity_log_in_words(self):
        self.client.force_login(self.owner)
        self.save(self.desk, *perms.ALL_KEYS)
        rows = ActivityLog.objects.filter(action='perms_save')
        logged = {w[1:] for r in rows for w in r.detail.split() if w.startswith('+') and '.' in w}
        self.assertEqual(logged, set(perms.ALL_KEYS))
        page = self.client.get(reverse('activity')).content.decode()
        self.assertNotIn('+orders.view', page)
        self.assertIn('تعديل صلاحيات', page)

    def test_never_themselves_the_owner_or_a_wider_account(self):
        self.assertEqual(self.save(self.helper, 'customers.view').status_code, 403)
        self.assertEqual(self.save(self.owner).status_code, 404)
        self.desk.workshop_perms = ['finance.view']
        self.desk.save()
        self.assertEqual(self.save(self.desk).status_code, 403)
        for name in ('payroll:account_toggle', 'payroll:account_delete'):
            for target in (self.desk, self.helper, self.owner):
                self.assertIn(self.post(name, target.pk).status_code, (403, 404), f'{name} {target.username}')
        self.assertEqual(self.post('payroll:employee_delete', self.employee.pk).status_code, 403)

    def test_no_password_change_through_the_employee_file(self):
        self.desk.workshop_perms = ['finance.view']
        self.desk.save()
        self.post('payroll:employee_edit', self.employee.pk, name='Emp', is_active='on', password='Zz-new-pass-991')
        self.desk.refresh_from_db()
        self.assertTrue(self.desk.check_password('pass123'))

    def test_editing_a_file_without_the_account_key_or_salary_key(self):
        self.grant('staff.edit', user=self.helper)
        self.post('payroll:employee_edit', self.employee.pk, name='Renamed', is_active='on', rate=1,
                  password='Zz-new-pass-991')
        self.employee.refresh_from_db()
        self.desk.refresh_from_db()
        self.assertEqual((self.employee.name, self.employee.rate), ('Renamed', 3000))
        self.assertTrue(self.desk.check_password('pass123'))
        self.assertEqual(self.client.get(reverse('payroll:technician_new')).status_code, 403)

    def test_a_new_account_starts_empty(self):
        self.client.force_login(self.owner)
        r = self.post('payroll:employee_new', name='N', pay_type='monthly', rate=1, is_active='on', access='admin',
                      username='newadmin', password='Zz-new-pass-991')
        u = User.objects.get(username='newadmin')
        self.assertEqual((u.role, u.workshop_perms), ('admin', []))
        self.assertIn(reverse('permissions'), r['Location'])

    def test_data_export_stays_with_the_owner(self):
        self.grant(*perms.ALL_KEYS)
        self.assertEqual(self.client.get(reverse('export_data')).status_code, 403)

    def test_another_workshop_is_out_of_reach(self):
        _ws, other, _c, _v = make_shop('B')
        stranger = User.objects.create_user('s', password='pass123', workshop=other.workshop, role='advisor')
        self.client.force_login(self.owner)
        self.assertEqual(self.save(stranger).status_code, 404)


PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='perm-media-') + '/media')
class UploadTests(Shop):
    def sign(self):
        sig = Signature(order=self.order, stage='in', signer_name='X')
        sig.image.save('sig-1-in.png', ContentFile(PNG), save=True)
        return sig

    def get(self, sig, key=''):
        return self.client.get(reverse('signature_image', args=[sig.pk]), {'k': key} if key else {})

    def test_a_signature_is_private_and_has_a_random_name(self):
        sig = self.sign()
        self.assertRegex(sig.image.name, r'^signatures/\d{4}/\d{2}/[0-9a-f]{32}\.png$')
        self.assertTrue((private_root() / sig.image.name).is_file())
        self.assertFalse(default_storage.exists(sig.image.name))
        self.assertEqual(self.get(sig).status_code, 404)                      # nobody signed in
        self.assertEqual(self.get(sig, 'wrong').status_code, 404)
        self.assertEqual(self.get(sig, self.billed.token).status_code, 404)  # another order's link
        for key in (self.order.token, self.claim.token):
            self.assertEqual(b''.join(self.get(sig, key).streaming_content), PNG)

    def test_staff_need_a_permission_that_shows_it(self):
        sig = self.sign()
        self.grant('parts.view')
        self.assertEqual(self.get(sig).status_code, 404)
        self.grant('claims.view')
        self.assertEqual(self.get(sig).status_code, 200)
        self.client.force_login(self.tech)
        self.assertEqual(self.get(sig).status_code, 200)                      # their own order
        self.order.assignments.all().delete()
        self.assertEqual(self.get(sig).status_code, 404)
        _ws, other, _c, _v = make_shop('B')
        self.client.force_login(other)
        self.assertEqual(self.get(sig).status_code, 404)

    def test_old_files_are_moved_only_when_asked(self):
        old = default_storage.save('signatures/2026/11/sig-9-in.png', ContentFile(PNG))
        sig = Signature.objects.create(order=self.order, stage='out', image=old)
        photo_old = default_storage.save('orders/2026/11/IMG_1.png', ContentFile(PNG))
        photo = OrderPhoto.objects.create(order=self.order, image=photo_old)
        self.assertEqual(self.get(sig, self.order.token).status_code, 200)    # still shown before the move
        call_command('secure_uploads', stdout=StringIO())
        self.assertTrue(default_storage.exists(old))
        call_command('secure_uploads', '--apply', stdout=StringIO())
        sig.refresh_from_db()
        photo.refresh_from_db()
        self.assertFalse(default_storage.exists(old))
        self.assertFalse(default_storage.exists(photo_old))
        self.assertTrue((private_root() / sig.image.name).is_file())
        self.assertTrue(default_storage.exists(photo.image.name))
        self.assertEqual(self.get(sig, self.order.token).status_code, 200)
        out = StringIO()
        call_command('secure_uploads', '--apply', stdout=out)
        self.assertIn('moved: 0 · missing: 0', out.getvalue())

    def test_backup_and_restore_carry_the_private_folder(self):
        sig = self.sign()
        folder = tempfile.mkdtemp(prefix='perm-bk-')
        call_command('backup', dir=folder, stdout=StringIO())
        (private_root() / sig.image.name).unlink()
        [archive] = Path(folder).glob('*.json.gz')
        call_command('restore', str(archive), '--yes', stdout=StringIO())
        self.assertEqual((private_root() / sig.image.name).read_bytes(), PNG)
