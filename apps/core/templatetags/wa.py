import re
from urllib.parse import quote

from django import template

register = template.Library()


def wa_url(phone, text, country_code='974'):
    """Click-to-chat WhatsApp link. Local numbers (no country code) get the workshop's default prefix."""
    digits = re.sub(r'\D', '', phone or '')
    if digits.startswith('00'):
        digits = digits[2:]
    elif digits.startswith('0'):
        digits = country_code + digits.lstrip('0')
    elif len(digits) <= 9:
        digits = country_code + digits
    return f'https://wa.me/{digits}?text={quote(text)}'


@register.simple_tag(takes_context=True)
def wa(context, phone, text):
    ws = context['request'].workshop
    return wa_url(phone, text, ws.phone_country_code if ws else '974')
