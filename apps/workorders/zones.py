"""Clickable zones of the interactive car map (top view, front of the car at the top)."""
ZONES = [
    ('engine', 'المحرك'),
    ('front_axle', 'المحور الأمامي (فرامل / تعليق / توجيه)'),
    ('electrical', 'الكهرباء واللوحة'),
    ('ac', 'المكيف'),
    ('transmission', 'ناقل الحركة (القير)'),
    ('fuel', 'الوقود'),
    ('rear_axle', 'المحور الخلفي'),
    ('exhaust', 'العادم'),
    ('tires', 'الإطارات'),
    ('body', 'الهيكل والزجاج'),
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
