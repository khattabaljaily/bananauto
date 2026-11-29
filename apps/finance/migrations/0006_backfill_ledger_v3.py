"""Post the ledger for money documents that existed before the finance app (idempotent).

Uses the live models on purpose (the sync rules live in services.py); if those ever change shape so this no longer
runs, empty ``backfill`` — every workshop that ran it already has its ledger, and ``manage.py ledger_sync`` remains.
"""
from django.db import migrations


def backfill(apps, schema_editor):
    from apps.core.models import Workshop
    from apps.finance.services import sync_workshop
    for ws_id in Workshop.objects.values_list('pk', flat=True):
        sync_workshop(ws_id)


class Migration(migrations.Migration):
    dependencies = [
        ('finance', '0005_entry_employee_entry_employee_amount_and_more'),
        ('billing', '0003_payment_cashbox'),
        ('core', '0014_expense_cashbox'),
        ('customers', '0007_packagepurchase_servicepackage_packageuse_and_more'),
        ('inventory', '0005_backfill_received_and_opening'),
        ('workorders', '0005_orderphoto_public_orderphoto_stage_and_more'),
        ('payroll', '0001_initial'),
    ]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
