"""Superseded by 0006_backfill_ledger_v3 (see 0002 for why the backfill keeps moving later).

The posting code reads columns that later migrations add (ledger entries gained employee columns in 0005), so running
it at this point on a fresh database would fail. Kept empty so the history is unchanged.
"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('finance', '0003_entry_kinds_purchase_return')]
    operations = []
