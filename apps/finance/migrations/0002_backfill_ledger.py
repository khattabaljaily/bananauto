"""Superseded by 0004_backfill_ledger_v2.

This used to post the ledger itself, but the posting code now reads stock-movement columns that only exist after
inventory 0004; running it first on a database that lacks them would fail. It stays (empty) so history is unchanged.
"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('finance', '0001_initial')]
    operations = []
