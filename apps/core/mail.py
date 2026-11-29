"""E-mails to a workshop's owner about its subscription: sign-up received, welcome, activation, rejection, payment, extension,
suspension. Every message is bilingual (Arabic, then English) because the account does not store a language.

Sending never breaks the page that triggered it: a failure is logged and the flow goes on. A workshop whose owner left the
(optional) e-mail field empty simply gets nothing."""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

log = logging.getLogger(__name__)

# kind -> (subject_ar, subject_en, body_ar, body_en); {name} workshop, {user} login name, {url} login address,
# {date} subscription end, {days} trial / extension days, {months}/{amount}/{number} payment
_T = {
    'received': (
        'استلمنا طلب تسجيل ورشتك — بنان أوتو', 'We received your sign-up request — Banan Auto',
        'أهلاً بك،\n\nاستلمنا طلب تسجيل ورشة «{name}» (اسم المستخدم: {user}).\n'
        'سيراجع فريق بنان الطلب ويفتح حساب الورشة، وتبدأ فترة التجربة من لحظة الموافقة.\n'
        'سنرسل لك رسالة أخرى فور التفعيل.',
        'Hello,\n\nWe received the sign-up request for the workshop "{name}" (username: {user}).\n'
        'The Banan team will review it and open your account; your trial starts the moment it is approved.\n'
        'We will e-mail you again as soon as it is active.'),
    'welcome': (
        'مرحباً بك في بنان أوتو', 'Welcome to Banan Auto',
        'أهلاً بك،\n\nتم فتح حساب ورشة «{name}» وتبدأ تجربتك المجانية الآن حتى {date} ({days} يوماً).\n'
        'اسم المستخدم: {user}\nادخل من هنا: {url}',
        'Hello,\n\nYour workshop "{name}" account is open and your free trial runs until {date} ({days} days).\n'
        'Username: {user}\nSign in here: {url}'),
    'activated': (
        'تم تفعيل حساب ورشتك — بنان أوتو', 'Your workshop account is active — Banan Auto',
        'أهلاً بك،\n\nوافقنا على طلب ورشة «{name}» وبدأت تجربتك المجانية حتى {date} ({days} يوماً).\n'
        'اسم المستخدم: {user}\nادخل من هنا: {url}',
        'Hello,\n\nWe approved the workshop "{name}" and your free trial runs until {date} ({days} days).\n'
        'Username: {user}\nSign in here: {url}'),
    'rejected': (
        'بخصوص طلب التسجيل — بنان أوتو', 'About your sign-up request — Banan Auto',
        'أهلاً بك،\n\nلم نتمكن من قبول طلب تسجيل ورشة «{name}» هذه المرة، وحُذفت بيانات الطلب.\n'
        'إذا كان هناك خطأ أو أردت التواصل معنا فراسلنا ونسعد بخدمتك.',
        'Hello,\n\nWe could not accept the sign-up request for "{name}" this time, and the request data was removed.\n'
        'If this is a mistake or you would like to talk to us, please get in touch.'),
    'payment': (
        'استلمنا دفعة اشتراكك — بنان أوتو', 'We received your subscription payment — Banan Auto',
        'أهلاً بك،\n\nسُجّلت دفعة اشتراك ورشة «{name}»: إيصال رقم {number}، المبلغ {amount}، ويغطي {months} شهراً.\n'
        'اشتراكك ساري حتى {date}. شكراً لثقتك.',
        'Hello,\n\nA subscription payment for "{name}" was recorded: receipt no. {number}, amount {amount}, covering {months} month(s).\n'
        'Your subscription is valid until {date}. Thank you.'),
    'extended': (
        'تم تمديد اشتراك ورشتك — بنان أوتو', 'Your subscription was extended — Banan Auto',
        'أهلاً بك،\n\nمددنا اشتراك ورشة «{name}» {days} يوماً، وأصبح ساري حتى {date}.',
        'Hello,\n\nWe extended the subscription of "{name}" by {days} day(s); it is now valid until {date}.'),
    'suspended': (
        'تم إيقاف حساب ورشتك — بنان أوتو', 'Your workshop account was suspended — Banan Auto',
        'أهلاً بك،\n\nأُوقف حساب ورشة «{name}» مؤقتاً. بياناتك محفوظة ولم يُحذف منها شيء.\nتواصل معنا لإعادة التفعيل.',
        'Hello,\n\nThe account of "{name}" was suspended. Your data is safe and nothing was deleted.\nPlease contact us to reactivate it.'),
    'reactivated': (
        'أُعيد تفعيل حساب ورشتك — بنان أوتو', 'Your workshop account is active again — Banan Auto',
        'أهلاً بك،\n\nأُعيد تفعيل حساب ورشة «{name}» ويمكنك الدخول الآن: {url}',
        'Hello,\n\nThe account of "{name}" is active again. You can sign in now: {url}'),
}


def site_url():
    return (getattr(settings, 'SITE_URL', '') or '').rstrip('/')


def owner_email(workshop):
    from apps.accounts.models import User
    u = User.objects.filter(workshop=workshop, role='owner', is_active=True).exclude(email='').order_by('id').first()
    return (u.email, u.get_username()) if u else (None, '')


def send_workshop_mail(kind, workshop, to=None, user='', **ctx):
    """Send message ``kind`` to the workshop's owner (or to ``to``). Returns True when it was handed to the mail server."""
    try:
        if not to:
            to, user = owner_email(workshop)
        if not to:
            return False
        sa, se, ba, be = _T[kind]
        ctx.update(name=workshop.name if hasattr(workshop, 'name') else str(workshop), user=user,
                   url=site_url() + reverse('login'))
        for k in ('date', 'days', 'months', 'amount', 'number'):
            ctx.setdefault(k, '')
        from apps.console.models import PlatformSettings
        contact = PlatformSettings.get().contact_whatsapp
        tail_ar = ('\n\nللتواصل: واتساب %s' % contact) if contact else ''
        tail_en = ('\n\nContact us on WhatsApp: %s' % contact) if contact else ''
        body = '%s%s\n\nفريق بنان أوتو\n\n— — —\n\n%s%s\n\nThe Banan Auto team\n' % (
            ba.format(**ctx), tail_ar, be.format(**ctx), tail_en)
        send_mail('%s | %s' % (sa, se), body, settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
        return True
    except Exception:
        log.exception('workshop mail %r failed', kind)
        return False
