"""Plain words for the codes the system stores (activity log, message box)."""
import re

from django import template
from django.utils.translation import gettext as _, gettext_noop as N

register = template.Library()

ACTIONS = {
    'account_delete': N('حذف حساب دخول'), 'advance_add': N('تسجيل سلفة'), 'advance_cancel': N('إلغاء سلفة'), 'backup': N('نسخة احتياطية'),
    'backup_download': N('تنزيل نسخة احتياطية'), 'broadcast': N('إرسال تعميم'), 'cashbox_save': N('حفظ خزينة'), 'claim_create': N('ملف مطالبة تأمين'),
    'claim_delete': N('حذف مطالبة تأمين'), 'claim_update': N('تعديل مطالبة تأمين'), 'customer_edit': N('تعديل عميل'), 'customer_approved': N('موافقة العميل'),
    'customer_rejected': N('رفض العميل للعرض'), 'customer_declined': N('رفض العميل لعمل إضافي'), 'customer_delete': N('حذف عميل'), 'vehicle_delete': N('حذف سيارة'),
    'part_delete': N('حذف قطعة'), 'supplier_delete': N('حذف مورّد'), 'employee_delete': N('حذف موظف أو فني'), 'employee_save': N('حفظ موظف أو فني'),
    'expense_add': N('تسجيل مصروف'), 'expense_delete': N('حذف مصروف'), 'export_data': N('تنزيل بيانات الورشة'), 'extra_add': N('عمل إضافي للعميل'),
    'incentive_add': N('حافز أو خصم'), 'incentive_cancel': N('إلغاء حافز أو خصم'), 'inspection': N('فحص سيارة'), 'invoice_create': N('إصدار فاتورة'),
    'invoice_edit': N('تعديل فاتورة'), 'item_add': N('إضافة بند'), 'item_delete': N('حذف بند'), 'order_assign': N('إسناد فني'), 'order_note': N('ملاحظة على أمر'),
    'order_status': N('تغيير حالة أمر'), 'order_take': N('استلام الفني لأمر'), 'package_cancel': N('إلغاء بيع باقة'), 'package_create': N('إنشاء باقة'),
    'package_sell': N('بيع باقة'), 'package_use': N('استخدام زيارة من باقة'), 'payment_add': N('تسجيل دفعة'), 'payment_cancel': N('إلغاء دفعة'),
    'refund_add': N('رد مبلغ لعميل'), 'payslip_add': N('كشف راتب'), 'payslip_pay': N('صرف راتب'), 'payslip_cancel': N('إلغاء كشف راتب'), 'payslip_delete': N('حذف مسودة راتب'),
    'po_from_low': N('أوامر شراء للنواقص'), 'po_receive': N('استلام أمر شراء'), 'roadside_order': N('أمر شغل من طلب طوارئ'), 'roadside_status': N('حالة طلب طوارئ'),
    'signature': N('توقيع العميل'), 'signature_delete': N('حذف توقيع'), 'settings': N('الإعدادات'), 'stock_count': N('جرد'), 'stock_move': N('حركة مخزون'),
    'stock_opening': N('رصيد افتتاحي للمخزون'), 'stock_reverse': N('عكس حركة مخزون'), 'team_add': N('إنشاء حساب دخول'), 'team_toggle': N('إيقاف أو تفعيل حساب'),
    'vehicle_edit': N('تعديل سيارة'), 'voucher_add': N('سند مالي'), 'voucher_cancel': N('إلغاء سند'), 'valet_order': N('أمر من طلب استلام وتوصيل'),
    'valet_status': N('حالة طلب استلام وتوصيل'), 'ticket_new': N('تذكرة دعم'), 'ticket_reply': N('رد على تذكرة'), 'ticket_close': N('إغلاق تذكرة'),
    'notification_sent': N('إرسال رسالة لعميل'), 'platform_login': N('دخول من فريق بنان'),
    'perms_save': N('تعديل صلاحيات'),
}
MESSAGES = {'extra': N('موافقة على عمل إضافي'), 'sos': N('طلب طوارئ'), 'valet': N('استلام وتوصيل'), 'booking': N('حجز'), 'reminder': N('تذكير صيانة')}


@register.filter
def action_name(code):
    return _(ACTIONS[code]) if code in ACTIONS else str(code).replace('_', ' ')


@register.filter
def message_kind(kind):
    from apps.workorders.models import WorkOrder
    head, _sep, rest = str(kind).partition(':')
    if head == 'status':
        return dict(WorkOrder.STATUSES).get(rest, rest)
    return _(MESSAGES[head]) if head in MESSAGES else head


def _permission_changes(text):
    """«level · +2 -1: +orders.view -finance.view» with each key by its name, under its section."""
    from apps.accounts.perms import SECTIONS
    names = {k: f"{s['name']}: {label}" for s in SECTIONS for k, label in s['perms']}
    head, sep, keys = text.partition(': ')
    level = head.split(' · ')[0]
    granted = [str(names[k[1:]]) for k in keys.split() if k[:1] == '+' and k[1:] in names]
    removed = [str(names[k[1:]]) for k in keys.split() if k[:1] == '-' and k[1:] in names]
    parts = [level]
    if granted:
        parts.append(_('أُضيف') + ' — ' + '، '.join(granted))
    if removed:
        parts.append(_('أُزيل') + ' — ' + '، '.join(removed))
    return ' · '.join(parts) if sep else text


def _stage(code):
    return _('فحص الاستلام') if code == 'in' else _('فحص التسليم')


def _code_in_detail(action, text):
    """The details that end in (or are) a stored code, per action. None when the action stores plain text."""
    from apps.accounts.models import User
    from apps.billing.models import Payment
    from apps.inventory.models import PurchaseOrder
    from apps.roadside.models import RoadsideRequest, ValetRequest
    from apps.workorders.models import InsuranceClaim
    if action in ('payment_add', 'payment_cancel'):
        methods = dict(Payment.METHODS)
        return re.sub(r'\((%s)\)$' % '|'.join(methods), lambda m: f'({methods[m[1]]})', text)
    if action in ('invoice_create', 'roadside_order', 'valet_order'):
        return re.sub(r'^order #(\d+)$', lambda m: _('أمر شغل #%(n)s') % {'n': m[1]}, text)
    if action == 'perms_save':
        return _permission_changes(text)
    if action == 'po_receive':
        m = re.match(r'^([\d.]+) lines · (\w+)$', text)
        return _('بنود مستلمة: %(n)s · %(s)s') % {'n': m[1], 's': dict(PurchaseOrder.STATUSES).get(m[2], m[2])} if m else text
    if action in ('signature', 'signature_delete') and text in ('in', 'out'):
        return _stage(text)
    if action == 'team_add':
        return dict(User.ROLES).get(text, text)
    model = {'roadside_status': RoadsideRequest, 'valet_status': ValetRequest, 'claim_update': InsuranceClaim}.get(action)
    if model:
        head, sep, code = text.rpartition(' → ')
        return f'{head}{sep}{dict(model.STATUSES).get(code, code)}'
    return None


@register.filter
def target_name(target, action):
    """The «on» column: a sent message stores its kind there."""
    return message_kind(target) if action == 'notification_sent' else target


@register.filter
def plain_detail(text, action=''):
    """Stored codes («received → quoted», «300 (cash)») read as words."""
    from apps.workorders.models import WorkOrder
    worded = _code_in_detail(action, str(text))
    if worded is not None:
        return worded
    names = dict(WorkOrder.STATUSES)
    text = re.sub(r'\b(%s)\b(?= → |$)|(?<=→ )\b(%s)\b' % ('|'.join(names), '|'.join(names)),
                  lambda m: str(names[m.group()]), str(text))
    text = re.sub(r'^(in|out): (\d+) points$', lambda m: _('%(stage)s: %(n)s نقاط') % {'stage': _stage(m[1]), 'n': m[2]}, text)
    return {'active': _('نشط'), 'suspended': _('موقوف')}.get(text, text)
