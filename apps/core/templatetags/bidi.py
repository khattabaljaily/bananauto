from django import template

register = template.Library()

LRI, PDI = '⁦', '⁩'  # left-to-right isolate ... pop directional isolate


def ltr_isolate(value):
    """Wrap a phone number / code so a right-to-left page cannot reorder it ('+97455512345' stayed '97455512345+').
    Works where HTML is not allowed: <option> text, JSON, titles."""
    value = '' if value is None else str(value)
    return f'{LRI}{value}{PDI}' if value else ''


@register.filter(name='ltr')
def _ltr(value):
    return ltr_isolate(value)
