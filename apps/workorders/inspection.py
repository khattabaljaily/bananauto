"""Fixed catalogue of the intake / delivery inspection. Codes are stored; labels are translated when shown."""
from django.utils.translation import gettext_lazy as _

LEVELS = [('ok', _('سليم'), '#2ee08a'), ('warn', _('يحتاج متابعة'), '#fba51a'), ('bad', _('يحتاج إصلاح'), '#ff5a4d'), ('na', _('لا ينطبق'), '#8a93a6')]
LEVEL_CODES = [c for c, _l, _c in LEVELS]
LEVEL_LABELS = {c: l for c, l, _c in LEVELS}
LEVEL_COLORS = {c: col for c, _l, col in LEVELS}

GROUPS = [
    ('body', _('الهيكل الخارجي'), [
        ('body_front', _('المصد والجناح الأمامي')), ('body_rear', _('المصد والجناح الخلفي')),
        ('body_sides', _('الأبواب والجوانب')), ('glass', _('الزجاج والمرايا')), ('paint', _('الدهان والخدوش'))]),
    ('lights', _('الإضاءة'), [
        ('head_lights', _('الأنوار الأمامية')), ('tail_lights', _('الأنوار الخلفية وأنوار الفرامل')),
        ('signals', _('إشارات الانعطاف'))]),
    ('fluids', _('السوائل'), [
        ('engine_oil', _('زيت المحرك')), ('coolant', _('ماء الرادياتير')), ('brake_fluid', _('زيت الفرامل')),
        ('wiper_fluid', _('ماء المساحات'))]),
    ('wheels', _('الإطارات والفرامل'), [
        ('tires_front', _('الإطارات الأمامية')), ('tires_rear', _('الإطارات الخلفية')), ('spare', _('الإطار الاحتياطي والعدة')),
        ('brake_pads', _('تيل الفرامل'))]),
    ('engine', _('المحرك والكهرباء'), [
        ('battery', _('البطارية')), ('belts', _('السيور والخراطيم')), ('leaks', _('تسريب تحت السيارة')),
        ('warning_lights', _('لمبات الإنذار في الطبلون'))]),
    ('interior', _('الداخل'), [
        ('ac', _('المكيف')), ('seats', _('المقاعد والتنجيد')), ('dash', _('الطبلون والشاشة')), ('belongings', _('أغراض شخصية داخل السيارة'))]),
]
POINTS = {code: label for _g, _t, pts in GROUPS for code, label in pts}
FUEL = [('0', _('فارغ')), ('25', '1/4'), ('50', '1/2'), ('75', '3/4'), ('100', _('ممتلئ'))]
STAGES = [('in', _('فحص الاستلام')), ('out', _('فحص التسليم'))]


def clean_results(post):
    """{code: level} for every catalogue point the form sent with a valid level."""
    out = {}
    for code in POINTS:
        v = post.get(f'p_{code}', '')
        if v in LEVEL_CODES and v != 'na':
            out[code] = v
        elif v == 'na':
            out[code] = 'na'
    return out


def grouped(results):
    """Catalogue as [(group title, [(code, label, level or '')])], for forms and read-only views."""
    return [(title, [(c, l, results.get(c, '')) for c, l in pts]) for _g, title, pts in GROUPS]


def findings(results):
    """Points the inspection flagged, worst first: [(code, label, level)]."""
    rank = {'bad': 0, 'warn': 1}
    return sorted(((c, POINTS[c], lv) for c, lv in results.items() if lv in rank and c in POINTS), key=lambda t: rank[t[2]])


def summary(results):
    counts = {k: 0 for k in LEVEL_CODES}
    for c, lv in results.items():
        if c in POINTS and lv in counts:
            counts[lv] += 1
    return counts
