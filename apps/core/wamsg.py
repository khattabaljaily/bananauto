"""Customer-facing WhatsApp texts. Built with gettext at call time (not import time) so they follow the active language."""
from django.utils.translation import gettext as _


def status_text(status, **ctx):
    texts = {
        'received': _('تم استلام سيارتك {plate} في {shop} وبدأنا بالفحص.'),
        'quoted': _('جهّزنا لك عرض السعر لسيارتك {plate}. تقدر تراجعه وتوافق عليه من الرابط:\n{url}'),
        'approved': _('شكراً لموافقتك، سنبدأ إصلاح سيارتك {plate} قريباً.'),
        'in_progress': _('سيارتك {plate} الآن قيد الإصلاح.'),
        'ready': _('سيارتك {plate} جاهزة للتسليم. بانتظارك في {shop}.'),
        'delivered': _('شكراً لثقتك بـ {shop}. نتمنى لك سلامة الطريق.'),
        'cancelled': _('تم إلغاء أمر الشغل الخاص بسيارتك {plate}. للاستفسار تواصل مع {shop}.'),
    }
    return texts[status].format(**ctx)


def reminder_text(name, plate, shop):
    return _('مرحباً {name}، حان موعد الصيانة الدورية لسيارتك {plate} في {shop}. نسعد بخدمتك.').format(
        name=name, plate=plate, shop=shop)


def booking_text(plate, date):
    return _('مرحباً، استلمنا طلب حجزك لسيارتك {plate} بتاريخ {date}. نؤكد لك الموعد قريباً.').format(
        plate=plate, date=date)
