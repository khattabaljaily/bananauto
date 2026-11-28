from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def money(value):
    """1000 -> 1,000 ; 1250.5 -> 1,250.50 ; 0 -> 0. Western digits, comma thousands, decimals only when present."""
    if value is None or value == '':
        return ''
    try:
        d = Decimal(str(value)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return value
    if d == d.to_integral_value():
        return f'{int(d):,}'
    return f'{d:,.2f}'
