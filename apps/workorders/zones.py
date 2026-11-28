"""Clickable zones of the interactive car map (top view, front of the car at the top)."""
from django.utils.translation import gettext_lazy as _
ZONES = [
    ('engine', _('المحرك')),
    ('front_axle', _('المحور الأمامي (فرامل / تعليق / توجيه)')),
    ('electrical', _('الكهرباء واللوحة')),
    ('ac', _('المكيف')),
    ('transmission', _('ناقل الحركة (القير)')),
    ('fuel', _('الوقود')),
    ('rear_axle', _('المحور الخلفي')),
    ('exhaust', _('العادم')),
    ('tires', _('الإطارات')),
    ('body', _('الهيكل والزجاج')),
]
ZONE_CODES = [c for c, _ in ZONES]
ZONE_LABELS = dict(ZONES)


def clean_zones(raw):
    """Comma string or list -> unique valid zone codes, order kept."""
    items = raw.split(',') if isinstance(raw, str) else (raw or [])
    seen = []
    for z in (i.strip() for i in items):
        if z in ZONE_LABELS and z not in seen:
            seen.append(z)
    return seen
