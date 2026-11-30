"""One reading of every number a person types: finite, two decimals at most, inside what the database column holds."""
from decimal import Decimal, InvalidOperation

CENT = Decimal('0.01')
MAX_MONEY = Decimal('9999999.99')    # the smallest money column is max_digits=10 (some are 8: pass their own maximum)
MAX_QTY = Decimal('999999.99')
_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫', '01234567890123456789.')


def number(raw, *, minimum=Decimal('0'), maximum=MAX_MONEY, allow_zero=True):
    """The value as a Decimal, or None when it is not an acceptable number (never raises)."""
    try:
        d = Decimal(str(raw).strip().translate(_DIGITS))
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite() or d.copy_abs() > maximum or d != d.quantize(CENT):
        return None
    if d < minimum or (not allow_zero and d == 0):
        return None
    return d.quantize(CENT)


def whole(raw, *, minimum=0, maximum=9_999_999):
    try:
        n = int(str(raw).strip().translate(_DIGITS))
    except ValueError:
        return None
    return n if minimum <= n <= maximum else None
