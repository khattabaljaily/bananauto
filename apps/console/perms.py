"""Sections of the platform console a staff member can be given. Superusers have all of them, and only they manage staff."""
from django.utils.translation import gettext_lazy as _

PERMS = [
    ('workshops', _('الورش: عرض وإنشاء وتعديل وإيقاف، واستخدام الذكاء الاصطناعي')),
    ('billing', _('الاشتراكات والمدفوعات والإيصالات وتقارير الدخل')),
    ('support', _('تذاكر الدعم وطلبات عروض الأسعار')),
    ('broadcasts', _('إرسال التعاميم للورش')),
    ('login_as', _('الدخول إلى ورشة بصفة مالكها')),
    ('system', _('إعدادات المنصة وسجل الإدارة والنسخ الاحتياطي وأشكال اللوحات')),
]
KEYS = [k for k, _label in PERMS]
