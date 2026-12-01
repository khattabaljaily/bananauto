"""What a workshop user may do. The one place that lists every permission and says which route needs which.

- the owner has everything and is never edited;
- an admin or an employee has exactly the keys ticked for them;
- a technician has the fixed, execution-only set in TECHNICIAN and nothing can be added to it.

Closed by default: a workshop route that is not in ROUTES is refused. A page that does more than one thing needs only
its viewing key in ROUTES; the view checks the key of each action itself (the keys marked in ACTION_ONLY).
"""
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext_lazy as _

OPEN = 'open'            # any signed-in user of the workshop (the page itself shows only what they may see)
OWNER_ONLY = 'owner'     # never grantable
TECH_ONLY = 'tech'       # the technician's own screens


def _s(key, name, *perms):
    return {'key': key, 'name': name, 'perms': perms}


# in the order of the side menu; the permissions page is drawn from this
SECTIONS = [
    _s('home', _('الرئيسية'),
       ('dashboard.money', _('عرض المبالغ والمستحقات في الرئيسية'))),
    _s('orders', _('أوامر الشغل'),
       ('orders.view', _('عرض الأوامر')), ('orders.create', _('إنشاء أمر واستقبال سيارة')),
       ('orders.items', _('بنود العرض والأعمال الإضافية')), ('orders.item_price', _('تحديد أسعار البنود')),
       ('orders.status', _('تغيير حالة الأمر')), ('orders.approve', _('تسجيل موافقة العميل')),
       ('orders.deliver', _('تسليم السيارة')), ('orders.cancel', _('إلغاء أمر غير مفوتر')),
       ('orders.cancel_billed', _('إلغاء أمر مفوتر أو مسلَّم')), ('orders.assign', _('إسناد الفني')),
       ('orders.follow', _('الملاحظات والصور والفحص')), ('orders.publish', _('إظهار الصور للعميل')),
       ('orders.sign', _('توقيع العميل')), ('orders.ai', _('استخدام الذكاء الاصطناعي'))),
    _s('bays', _('لوحة الورشة'),
       ('bays.view', _('عرض اللوحة')), ('bays.manage', _('إدارة المنصات والتوزيع'))),
    _s('claims', _('مطالبات التأمين'),
       ('claims.view', _('عرض وطباعة')), ('claims.edit', _('إنشاء وتعديل')), ('claims.delete', _('حذف'))),
    _s('sos', _('طلبات الطوارئ'),
       ('sos.view', _('عرض')), ('sos.manage', _('متابعة وتحويل إلى أمر'))),
    _s('valet', _('الاستلام والتوصيل'),
       ('valet.view', _('عرض')), ('valet.manage', _('متابعة وتحويل إلى أمر'))),
    _s('customers', _('العملاء والسيارات'),
       ('customers.view', _('عرض')), ('customers.add', _('إضافة')), ('customers.edit', _('تعديل')),
       ('customers.delete', _('حذف'))),
    _s('bookings', _('طلبات الحجز'),
       ('bookings.view', _('عرض')), ('bookings.manage', _('معالجة'))),
    _s('messages', _('التذكيرات وصندوق الرسائل'),
       ('messages.view', _('عرض')), ('messages.send', _('إرسال وتجاهل'))),
    _s('packages', _('باقات الخدمة'),
       ('packages.view', _('عرض')), ('packages.sell', _('بيع')), ('packages.price', _('تغيير سعر البيع')),
       ('packages.manage', _('إنشاء وإيقاف الباقات')), ('packages.cancel', _('إلغاء البيع'))),
    _s('invoices', _('الفواتير'),
       ('invoices.view', _('عرض وطباعة')), ('invoices.create', _('إصدار')), ('invoices.pay', _('قبض دفعة')),
       ('invoices.edit', _('تعديل وخصم ومرتجع')), ('invoices.cancel_payment', _('إلغاء دفعة')),
       ('invoices.refund', _('رد مبلغ للعميل'))),
    _s('finance', _('الحسابات والخزائن'),
       ('finance.view', _('عرض الحسابات وكشوف الحساب')), ('finance.voucher_add', _('إضافة سند')),
       ('finance.voucher_cancel', _('إلغاء سند')), ('finance.cashboxes', _('إدارة الخزائن'))),
    _s('expenses', _('المصروفات'),
       ('expenses.view', _('عرض')), ('expenses.add', _('إضافة')), ('expenses.delete', _('حذف'))),
    _s('payslips', _('كشوف الرواتب'),
       ('payslips.view', _('عرض')), ('payslips.create', _('إنشاء كشف')), ('payslips.pay', _('صرف')),
       ('payslips.cancel', _('إلغاء وحذف'))),
    _s('advances', _('السلف'),
       ('advances.view', _('عرض')), ('advances.add', _('إضافة')), ('advances.cancel', _('إلغاء'))),
    _s('incentives', _('الحوافز والخصومات'),
       ('incentives.view', _('عرض')), ('incentives.add', _('إضافة')), ('incentives.cancel', _('إلغاء'))),
    _s('reports', _('التقارير'),
       ('labor_report.view', _('تكلفة العمالة')), ('reports.view', _('تقارير الورشة والأرباح'))),
    _s('parts', _('المخزن'),
       ('parts.view', _('عرض القطع')), ('parts.add', _('إضافة')), ('parts.edit', _('تعديل')),
       ('parts.delete', _('حذف')), ('parts.cost', _('رؤية التكلفة وتعديلها')), ('parts.price', _('تعديل سعر البيع')),
       ('parts.opening', _('إدخال كمية افتتاحية'))),
    _s('stock', _('حركات المخزن والجرد'),
       ('stock.view', _('عرض الحركات')), ('stock.purchase', _('شراء مباشر')), ('stock.return', _('مرتجع لمورّد')),
       ('stock.damage', _('تالف وفاقد')), ('stock.reverse', _('عكس حركة')), ('stock.count', _('الجرد')),
       ('stock.report', _('تقرير المخزون'))),
    _s('suppliers', _('الموردون'),
       ('suppliers.view', _('عرض')), ('suppliers.edit', _('إضافة وتعديل')), ('suppliers.delete', _('حذف'))),
    _s('po', _('أوامر الشراء'),
       ('po.view', _('عرض')), ('po.manage', _('إنشاء وتعديل وإرسال وإلغاء')), ('po.receive', _('استلام البضاعة'))),
    _s('staff', _('الموظفون والفنيون'),
       ('staff.view', _('عرض')), ('staff.edit', _('إضافة وتعديل الملف')), ('staff.salary', _('الراتب ونظام الأجر')),
       ('staff.delete', _('حذف'))),
    _s('admin', _('الإدارة'),
       ('users.manage', _('حسابات الدخول والصلاحيات')), ('settings.manage', _('إعدادات الورشة والصفحة العامة')),
       ('activity.view', _('سجل النشاط'))),
]

ALL_KEYS = tuple(k for s in SECTIONS for k, _label in s['perms'])

# route name -> the key(s) that open it; a tuple means any one of them
ROUTES = {
    # home and personal pages
    'dashboard': OPEN, 'search': OPEN, 'alerts': OPEN, 'alerts_api': OPEN, 'alerts_read_all': OPEN,
    'alert_open': OPEN,
    'support': OPEN, 'support_new': OPEN, 'support_ticket': OPEN, 'support_close': OPEN, 'news': OPEN,
    # work orders
    'orders:list': 'orders.view', 'orders:detail': 'orders.view',
    'orders:create': 'orders.create', 'orders:quick': 'orders.create', 'orders:quick_plate': 'orders.create',
    'orders:quick_lookup': 'orders.create',
    'orders:item_add': 'orders.items', 'orders:item_delete': 'orders.items', 'orders:extra_add': 'orders.items',
    'orders:use_package': 'orders.items', 'orders:save_zones': 'orders.items',
    'orders:apply_suggestions': 'orders.items',
    'orders:set_status': ('orders.status', 'orders.approve', 'orders.deliver', 'orders.cancel',
                          'orders.cancel_billed'),
    'orders:assign': 'orders.assign', 'orders:unassign': 'orders.assign', 'orders:item_technician': 'orders.assign',
    'orders:items_delete': 'orders.items',
    # type-ahead that returns names, phones and ID numbers: only for those who see or enter customers
    'customers:suggest': ('customers.view', 'customers.add', 'orders.create'),
    'orders:note_add': 'orders.follow', 'orders:photo_add': 'orders.follow', 'orders:inspect': 'orders.follow',
    'orders:photo_toggle': 'orders.publish',
    'orders:sign': 'orders.sign', 'orders:sign_delete': 'orders.sign',
    'orders:diagnose': 'orders.ai', 'orders:explain': 'orders.ai', 'orders:photo_analyze': 'orders.ai',
    'orders:obd': 'orders.ai',
    'orders:bays': 'bays.view',
    'orders:bay_create': 'bays.manage', 'orders:bay_assign': 'bays.manage', 'orders:bay_delete': 'bays.manage',
    'orders:estimate': 'bays.manage',
    'orders:claims': 'claims.view', 'orders:claim_print': 'claims.view',
    'orders:claim': 'claims.edit', 'orders:claim_new': 'claims.edit', 'orders:claim_delete': 'claims.delete',
    'orders:mine': TECH_ONLY, 'orders:take': TECH_ONLY,
    # roadside and valet
    'roadside:list': 'sos.view', 'roadside:detail': 'sos.view',
    'roadside:update': 'sos.manage', 'roadside:to_order': 'sos.manage',
    'roadside:valet_list': 'valet.view', 'roadside:valet_detail': 'valet.view',
    'roadside:valet_update': 'valet.manage', 'roadside:valet_to_order': 'valet.manage',
    # customers
    'customers:list': 'customers.view', 'customers:detail': 'customers.view',
    'customers:vehicle_detail': 'customers.view', 'customers:sticker': 'customers.view',
    'customers:create': 'customers.add', 'customers:vehicle_create': 'customers.add',
    'customers:customer_edit': 'customers.edit', 'customers:vehicle_edit': 'customers.edit',
    'customers:customer_delete': 'customers.delete', 'customers:vehicle_delete': 'customers.delete',
    'customers:bookings': 'bookings.view', 'customers:booking_done': 'bookings.manage',
    'customers:reminders': 'messages.view', 'notifications': 'messages.view',
    'customers:reminder_send': 'messages.send', 'notification_send': 'messages.send',
    'notification_skip': 'messages.send',
    'customers:packages': 'packages.view', 'customers:package_sell': 'packages.sell',
    'customers:package_toggle': 'packages.manage', 'customers:package_cancel': 'packages.cancel',
    # invoices and money
    'invoices:list': 'invoices.view', 'invoices:detail': 'invoices.view', 'invoices:print': 'invoices.view',
    'invoices:create': 'invoices.create', 'invoices:pay': 'invoices.pay', 'invoices:edit': 'invoices.edit',
    'invoices:payment_cancel': 'invoices.cancel_payment', 'invoices:refund': 'invoices.refund',
    'finance:home': 'finance.view', 'finance:entries': 'finance.view', 'finance:cashbox': 'finance.view',
    'finance:customer': 'finance.view', 'finance:supplier': 'finance.view', 'finance:employee': 'finance.view',
    'finance:voucher_add': 'finance.voucher_add', 'finance:voucher_cancel': 'finance.voucher_cancel',
    'finance:cashboxes': 'finance.cashboxes',
    'expenses': 'expenses.view', 'expense_delete': 'expenses.delete',
    'payroll:payslips': 'payslips.view', 'payroll:payslip': 'payslips.view',
    'payroll:payslip_new': 'payslips.create', 'payroll:payslip_pay': 'payslips.pay',
    'payroll:payslip_cancel': 'payslips.cancel', 'payroll:payslip_delete': 'payslips.cancel',
    'payroll:advances': 'advances.view', 'payroll:advance_cancel': 'advances.cancel',
    'payroll:incentives': 'incentives.view', 'payroll:incentive_cancel': 'incentives.cancel',
    'payroll:report': 'labor_report.view', 'reports:overview': 'reports.view',
    # stock and purchasing
    'inventory:list': 'parts.view', 'inventory:history': 'parts.view', 'inventory:create': 'parts.add',
    'inventory:edit': 'parts.edit', 'inventory:delete': 'parts.delete',
    'inventory:movements': 'stock.view', 'inventory:move': ('stock.purchase', 'stock.return', 'stock.damage'),
    'inventory:movement_reverse': 'stock.reverse', 'inventory:count': 'stock.count',
    'inventory:report': 'stock.report',
    'inventory:suppliers': 'suppliers.view', 'inventory:supplier_new': 'suppliers.edit',
    'inventory:supplier_edit': 'suppliers.edit', 'inventory:supplier_delete': 'suppliers.delete',
    'inventory:po_list': 'po.view', 'inventory:po_detail': 'po.view', 'inventory:po_from_low': 'po.manage',
    'inventory:po_update': ('po.manage', 'po.receive'),
    # people and administration
    'payroll:home': 'staff.view', 'payroll:technicians': 'staff.view',
    'payroll:employee_new': 'staff.edit', 'payroll:employee_edit': 'staff.edit',
    'payroll:technician_new': 'staff.edit', 'payroll:technician_edit': 'staff.edit',
    'payroll:employee_delete': 'staff.delete',
    'payroll:account_toggle': 'users.manage', 'payroll:account_delete': 'users.manage',
    'workshop_settings': 'settings.manage', 'public_settings': 'settings.manage',
    'public_service_add': 'settings.manage', 'public_service_delete': 'settings.manage',
    'activity': 'activity.view', 'permissions': 'users.manage',
    'export_data': OWNER_ONLY, 'my_receipt': OWNER_ONLY,
    # open to every user even when the subscription is locked; the view limits the payments to the owner
    'subscription': OPEN,
}

# routes that need a second key on top of the one above
ALSO = {'payroll:technician_new': 'users.manage'}   # a new technician is a new sign-in account

# checked inside a view, never enough to open a route by themselves
ACTION_ONLY = (
    'dashboard.money', 'orders.item_price', 'packages.price', 'expenses.add', 'advances.add', 'incentives.add',
    'parts.cost', 'parts.price', 'parts.opening', 'staff.salary',
)

TECHNICIAN = frozenset(('orders.view', 'orders.status', 'orders.follow', 'orders.ai', 'bays.view'))
# `orders.ai` opens four routes; a technician only ever had the fault-code lookup
TECHNICIAN_BLOCKED = frozenset(('orders:diagnose', 'orders:explain', 'orders:photo_analyze'))

# what an office employee could do before permissions existed: existing accounts keep exactly this
OFFICE_DEFAULT = tuple(k for k in ALL_KEYS if k.split('.')[0] in (
    'orders', 'bays', 'claims', 'sos', 'valet', 'customers', 'bookings', 'messages', 'packages', 'invoices',
    'parts', 'stock', 'suppliers', 'po',
) and k not in (
    'orders.cancel_billed', 'customers.delete', 'packages.price', 'packages.manage', 'packages.cancel',
    'invoices.edit', 'invoices.cancel_payment', 'invoices.refund', 'parts.delete', 'stock.reverse',
    'suppliers.delete',
))


def default_perms():
    return list(OFFICE_DEFAULT)


def require(user, key):
    """For an action inside a page: stop here without ``key``."""
    if not has(user, key):
        raise PermissionDenied


class Can:
    """Templates: ``{% if can.invoices_pay %}`` (the dot of the key becomes an underscore)."""

    def __init__(self, user):
        self.user = user

    def __getitem__(self, name):
        if name.startswith('menu_'):
            return any(has(self.user, k) for k in _MENUS[name[5:]])
        key = name.replace('_', '.', 1) if name not in _BY_NAME else _BY_NAME[name]
        return has(self.user, key)


_BY_NAME = {k.replace('.', '_'): k for k in ALL_KEYS}
# a side-menu group is drawn when the person may open at least one of its screens
_MENUS = {
    'ops': ('orders.view', 'bays.view', 'orders.ai', 'sos.view', 'valet.view', 'claims.view'),
    'cust': ('customers.view', 'bookings.view', 'messages.view', 'packages.view'),
    'money': ('invoices.view', 'finance.view', 'expenses.view', 'payslips.view', 'advances.view', 'incentives.view',
              'labor_report.view', 'reports.view'),
    'stock': ('parts.view', 'po.view', 'suppliers.view', 'stock.view', 'stock.count', 'stock.report'),
    'hr': ('staff.view',),
    # who sees the prices on an order, and who sees what employees are paid
    'prices': ('orders.items', 'orders.item_price', 'orders.approve', 'invoices.view'),
    'wages': ('staff.salary', 'payslips.view'),
    'balances': ('finance.view', 'payslips.view', 'advances.view'),
    'move': ('stock.purchase', 'stock.return', 'stock.damage'),
    'admin': ('settings.manage', 'activity.view', 'users.manage'),
}


def has(user, key):
    """Whether ``user`` holds ``key``."""
    if user.role == 'owner':
        return True
    if user.role == 'technician':
        return key in TECHNICIAN
    return key in ALL_KEYS and key in (user.workshop_perms or [])


def may_open(user, route):
    """Whether ``user`` may reach the route named ``route``. A route that was never classified is refused to everyone,
    the owner included, so it cannot go unnoticed."""
    need = ROUTES.get(route)
    if need is None:
        return False
    if need == OPEN:
        return True
    if need == TECH_ONLY:
        return user.role == 'technician'
    if need == OWNER_ONLY:
        return user.role == 'owner'
    if user.role == 'technician' and route in TECHNICIAN_BLOCKED:
        return False
    if route in ALSO and not has(user, ALSO[route]):
        return False
    return any(has(user, k) for k in ((need,) if isinstance(need, str) else need))


def can_manage(actor, target):
    """Whether ``actor`` may change ``target``'s account (password, suspension, deletion, permissions).
    Nobody touches the owner or themselves; a non-owner never touches someone holding a key they lack."""
    if target.role == 'owner' or actor.pk == target.pk or not has(actor, 'users.manage'):
        return False
    if actor.role == 'owner' or target.role == 'technician':
        return True
    return set(target.workshop_perms or []) <= set(actor.workshop_perms or [])


def clean_grant(actor, ticked):
    """What is saved when ``actor`` ticks ``ticked``: only keys they hold themselves, and whoever may act in a section
    may also open it."""
    allowed = set(grantable(actor))
    keys = set(ticked) & allowed
    keys |= {f"{k.split('.')[0]}.view" for k in keys} & allowed
    return [k for k in ALL_KEYS if k in keys]


def grantable(actor):
    """The keys ``actor`` may give to someone else."""
    return tuple(k for k in ALL_KEYS if has(actor, k))
