"""The language of everything a customer reads. Never the staff member's interface and never the phone's browser:
what the customer picked on their own link, else the language saved on their record, else Arabic."""
from functools import wraps

from django.http import HttpResponseRedirect
from django.utils import translation

DEFAULT = 'ar'
CHOICES = [('ar', 'العربية'), ('en', 'English')]
CODES = {c for c, _label in CHOICES}
COOKIE = 'bananauto_customer_lang'


def of(customer):
    lang = getattr(customer, 'language', '')
    return lang if lang in CODES else DEFAULT


def customer_page(customer_of=None):
    """For public (no login) pages. ``customer_of(**url_kwargs)`` returns the saved language of the link's customer."""
    def decorate(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            picked = request.GET.get('lang')
            if request.method == 'GET' and picked in CODES:
                query = request.GET.copy()
                del query['lang']
                response = HttpResponseRedirect(request.path + (f'?{query.urlencode()}' if query else ''))
                # remembered for this link only (/v/<token>/ covers its sos and valet pages too)
                response.set_cookie(COOKIE, picked, max_age=86400 * 365, samesite='Lax',
                                    path='/'.join(request.path.split('/')[:3]) + '/')
                return response
            lang = request.COOKIES.get(COOKIE)
            if lang not in CODES:
                saved = customer_of(**kwargs) if customer_of else None
                lang = saved if saved in CODES else DEFAULT
            staff_lang = getattr(request, 'LANGUAGE_CODE', None)
            with translation.override(lang):
                request.LANGUAGE_CODE = lang
                try:
                    response = view(request, *args, **kwargs)
                finally:
                    request.LANGUAGE_CODE = staff_lang
            response.headers['Content-Language'] = lang
            return response
        return wrapper
    return decorate
