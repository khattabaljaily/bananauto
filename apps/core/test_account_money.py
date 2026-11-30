"""Found while testing the remaining screens (2026-11-30): password reset and cancelling a subscription payment."""
from datetime import timedelta

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts.models import LoginFailure, User
from apps.console import services
from apps.core.models import Workshop
from apps.workorders.tests import make_shop


class PasswordReset(TestCase):
    def setUp(self):
        self.ws, self.owner, _c, _v = make_shop('A')
        self.owner.email = 'owner@qa.invalid'
        self.owner.save()

    def sign_in(self, password):
        self.client.post(reverse('login'), {'username': 'u_A', 'password': password})
        return '_auth_user_id' in self.client.session

    def test_a_reset_password_opens_a_locked_sign_in(self):
        for i in range(5):
            self.sign_in(f'wrong{i}')
        self.assertFalse(self.sign_in('pass123'))      # locked
        url = reverse('password_reset_confirm', args=[urlsafe_base64_encode(force_bytes(self.owner.pk)),
                                                      default_token_generator.make_token(self.owner)])
        form_url = self.client.get(url).url
        self.client.post(form_url, {'new_password1': 'New-pass-2026', 'new_password2': 'New-pass-2026'})
        self.assertTrue(self.sign_in('New-pass-2026'))

    def test_reset_mail_cannot_flood_the_owner(self):
        for _i in range(10):
            r = self.client.post(reverse('password_reset'), {'email': 'u_A'})
            self.assertRedirects(r, reverse('password_reset_done'))     # the same answer every time
        self.assertEqual(len(mail.outbox), 3)
        LoginFailure.objects.update(at=timezone.now() - timedelta(minutes=16))
        self.client.post(reverse('password_reset'), {'email': 'u_A'})
        self.assertEqual(len(mail.outbox), 4)                           # later it works again

    def test_reset_requests_do_not_lock_the_sign_in(self):
        for _i in range(10):
            self.client.post(reverse('password_reset'), {'email': 'u_A'})
        self.assertTrue(self.sign_in('pass123'))


class CancelSubscriptionPayment(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_superuser('root', password='pass123')

    def shop(self, ends):
        return Workshop.objects.create(name=f'w{Workshop.objects.count()}', subscription_ends=ends)

    def pay(self, ws, months=1):
        p = services.record_payment(ws, self.admin, 300, months)
        ws.refresh_from_db()
        return p

    def cancel(self, ws, p):
        services.void_payment(p, self.admin, 'mistake')
        ws.refresh_from_db()
        return ws.subscription_ends

    def test_the_end_date_returns_to_what_it_was(self):
        for before in (self.today + timedelta(days=10), self.today - timedelta(days=60), None):
            ws = self.shop(before)
            self.assertEqual(self.cancel(ws, self.pay(ws)), before, before)

    def test_free_days_given_after_the_payment_are_kept_and_the_paid_months_are_not(self):
        ws = self.shop(self.today + timedelta(days=10))
        p = self.pay(ws)
        ws.subscription_ends += timedelta(days=10)
        ws.save()
        self.assertEqual(self.cancel(ws, p), self.today + timedelta(days=20))

    def test_two_payments_with_free_days_between_them(self):
        ws = self.shop(self.today + timedelta(days=10))
        a = self.pay(ws)
        ws.subscription_ends += timedelta(days=5)
        ws.save()
        b = self.pay(ws)
        self.assertEqual(self.cancel(ws, b), a.period_end + timedelta(days=5))
        self.assertEqual(self.cancel(ws, a), self.today + timedelta(days=15))

    def test_a_payment_saved_before_the_end_date_was_recorded(self):
        ws = self.shop(self.today + timedelta(days=10))
        p = self.pay(ws)
        type(p).objects.filter(pk=p.pk).update(ends_before=None, ends_before_known=False)
        ws.subscription_ends += timedelta(days=10)
        ws.save()
        self.assertEqual(self.cancel(ws, p), self.today + timedelta(days=20))
