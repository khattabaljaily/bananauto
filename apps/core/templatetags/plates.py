from django import template

register = template.Library()
_AR = str.maketrans('0123456789', '٠١٢٣٤٥٦٧٨٩')


@register.filter
def arabic_digits(value):
    """12345 -> ١٢٣٤٥ (army plates print Arabic-Indic digits above the Latin ones)."""
    return str(value).translate(_AR)


@register.filter
def serial_parts(value):
    """Diplomatic plates: 'serial-embassy' (e.g. 12-034) -> ['12', '034']; a single number -> ['12034']."""
    s = str(value).replace(' ', '-').replace('/', '-')
    parts = [p for p in s.split('-') if p]
    return parts[:2] if len(parts) >= 2 else [str(value)]


@register.filter
def words(value):
    """'هيئة سياسية' -> ['هيئة', 'سياسية'] (printed on two lines)."""
    return str(value).split(None, 1)
