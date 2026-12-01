"""Finding the customer who is already registered, so one person is not entered twice: by QID, phone or name."""
import re

from django.utils.translation import gettext as _

from apps.core.numbers import _DIGITS
from apps.core.text import fold
from .models import Customer

QID_MIN, QID_MAX = 5, 15


def digits(raw):
    return re.sub(r'\D', '', str(raw or '').translate(_DIGITS))


def clean_qid(raw):
    """The QID as bare digits ('' when empty), or None when what was typed is not a number of a sensible length."""
    raw = str(raw or '').strip()
    if not raw:
        return ''
    bare = re.sub(r'[\s-]', '', raw.translate(_DIGITS))
    return bare if re.fullmatch(r'\d{%d,%d}' % (QID_MIN, QID_MAX), bare) else None


def _local(phone):
    return digits(phone).lstrip('0')      # 00974…, 05… and 5… start the same once the leading zeros go


def same_phone(a, b):
    """The same number however it was typed: spaces, +, 00 and the country code do not make it another person."""
    a, b = _local(a), _local(b)
    if not a or not b:
        return False
    short, long = sorted((a, b), key=len)
    return a == b or (len(short) >= 8 and long.endswith(short))


def by_phone(workshop, phone, exclude=None):
    if not _local(phone):
        return []
    ids = [pk for pk, stored in Customer.objects.filter(workshop=workshop).values_list('pk', 'phone')
           if pk != exclude and same_phone(stored, phone)]
    return list(Customer.objects.filter(pk__in=ids).order_by('pk')) if ids else []


def by_qid(workshop, qid, exclude=None):
    return Customer.objects.filter(workshop=workshop, qid=qid).exclude(pk=exclude).first() if qid else None


def by_name(workshop, name, exclude=None):
    wanted = fold(name)
    if not wanted:
        return []
    ids = [pk for pk, stored in Customer.objects.filter(workshop=workshop).values_list('pk', 'name')
           if pk != exclude and fold(stored) == wanted]
    return list(Customer.objects.filter(pk__in=ids).order_by('pk')) if ids else []


def suggest(workshop, query, limit=8):
    """Customers matching what is being typed: a number looks in phones and QIDs, words look in names."""
    query = str(query or '').strip()[:80]
    rows = Customer.objects.filter(workshop=workshop).values_list('pk', 'name', 'phone', 'qid')
    if re.fullmatch(r'[\d\s+()-]+', query.translate(_DIGITS)):
        number = digits(query)
        if len(number) < 3:
            return []
        local = number.lstrip('0')
        found = [pk for pk, _n, phone, qid in rows
                 if number in qid or (len(local) >= 3 and (local in digits(phone) or same_phone(phone, number)))]
    else:
        words = fold(query).split()
        if len(fold(query)) < 2:
            return []
        hits = [(not fold(name).startswith(words[0]), name, pk) for pk, name, _p, _q in rows
                if all(w in fold(name) for w in words)]
        found = [pk for _s, _n, pk in sorted(hits)]
    found = found[:limit]
    by_pk = {c.pk: c for c in Customer.objects.filter(pk__in=found).prefetch_related('vehicles')}
    return [by_pk[pk] for pk in found]


def resolve(workshop, *, name, phone, qid, customer_id=None, confirmed_new=False):
    """Whose is a car being registered? Returns (customer, error, note); customer None without an error means
    «a new customer». Nothing is saved here."""
    if customer_id:
        chosen = Customer.objects.filter(workshop=workshop, pk=customer_id).first()
        if not chosen:
            return None, _('العميل المختار غير موجود. اختره من جديد.'), ''
        if qid and chosen.qid and chosen.qid != qid:
            return None, _('الرقم الشخصي المكتوب يختلف عن المسجل للعميل «%(n)s».') % {'n': chosen.name}, ''
        other = by_qid(workshop, qid, exclude=chosen.pk)
        if other:
            return None, _('هذا الرقم الشخصي مسجل للعميل «%(n)s».') % {'n': other.name}, ''
        return chosen, '', ''
    if not (name and phone):
        return None, _('سيارة جديدة: أدخل اسم العميل وهاتفه.'), ''
    holder, callers = by_qid(workshop, qid), by_phone(workshop, phone)
    if holder:
        if callers and holder not in callers:
            return None, _('الرقم الشخصي للعميل «%(a)s» ورقم الهاتف للعميل «%(b)s». اختر العميل الصحيح من الاقتراحات.') % {
                'a': holder.name, 'b': callers[0].name}, ''
        return holder, '', _('رُبطت السيارة بالعميل المسجل «%(n)s» (نفس الرقم الشخصي).') % {'n': holder.name}
    if callers:
        named = [c for c in callers if fold(c.name) == fold(name)]
        if len(callers) > 1 and not named:
            return None, _('رقم الهاتف مسجل لأكثر من عميل. اختر العميل من الاقتراحات.'), ''
        found = (named or callers)[0]
        if qid and found.qid and found.qid != qid:
            return None, _('رقم الهاتف مسجل للعميل «%(n)s» برقم شخصي مختلف.') % {'n': found.name}, ''
        return found, '', _('رُبطت السيارة بالعميل المسجل «%(n)s» (نفس رقم الهاتف).') % {'n': found.name}
    twins = by_name(workshop, name)
    if twins and not confirmed_new:
        return None, _('يوجد عميل مسجل بنفس الاسم «%(n)s». اختره من الاقتراحات، أو أكّد أنه شخص آخر.') % {'n': twins[0].name}, ''
    return None, '', ''
