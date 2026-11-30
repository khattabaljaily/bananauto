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


def extra_text(plate, shop, url):
    return _('أثناء إصلاح سيارتك {plate} في {shop} ظهرت أعمال إضافية تحتاج موافقتك. راجعها ووافق من الرابط:\n{url}').format(
        plate=plate, shop=shop, url=url)


def sos_text(status, plate, shop, driver='', eta_url=''):
    texts = {
        'dispatched': _('وصلنا طلب المساعدة لسيارتك {plate}. السائق {driver} في الطريق إليك. تابع الحالة:\n{url}'),
        'towed': _('تم سحب سيارتك {plate} إلى {shop}. سنبدأ الفحص قريباً.'),
        'closed': _('تم إغلاق طلب المساعدة لسيارتك {plate}. نتمنى لك السلامة. {shop}'),
    }
    return texts[status].format(plate=plate, shop=shop, driver=driver, url=eta_url)


def valet_text(status, kind, plate, shop, when='', driver='', url=''):
    pick = kind == 'pickup'
    texts = {
        'scheduled': _('تم تأكيد موعد استلام سيارتك {plate} من {shop}: {when}.\n{url}') if pick else
                     _('تم تأكيد موعد توصيل سيارتك {plate} من {shop}: {when}.\n{url}'),
        'on_way': _('السائق {driver} في الطريق لاستلام سيارتك {plate}.\n{url}') if pick else
                  _('السائق {driver} في الطريق لتوصيل سيارتك {plate}.\n{url}'),
        'done': _('تم استلام سيارتك {plate} وهي الآن في {shop}.') if pick else _('تم توصيل سيارتك {plate}. شكراً لثقتك بـ {shop}.'),
    }
    return texts[status].format(plate=plate, shop=shop, when=when, driver=driver, url=url)
