"""Day boundaries as aware datetimes.

Filtering with ``field__date`` makes the database convert time zones itself; MySQL
returns NULL for that unless its time-zone tables are loaded, so every daily total
silently becomes 0. Comparing against these bounds works the same on every backend.
"""
from datetime import datetime, time, timedelta

from django.utils import timezone


def day_start(d):
    """Midnight of date ``d`` in the active (workshop) time zone."""
    return timezone.make_aware(datetime.combine(d, time.min))


def day_range(start, end=None):
    """Lookup kwargs suffixes for [start, end) where end defaults to the day after start."""
    end = end or start + timedelta(days=1)
    return day_start(start), day_start(end)
