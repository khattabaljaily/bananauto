"""Error pages that are part of the product (the CSRF one replaces Django's technical page)."""
from django.shortcuts import render


def csrf_failure(request, reason=''):
    """A form sent from a page that is too old (another sign-in since, or the cookies were cleared)."""
    return render(request, '403_csrf.html', status=403)
