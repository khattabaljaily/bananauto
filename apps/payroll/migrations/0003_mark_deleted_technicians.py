from django.db import migrations
from django.utils import timezone


def mark(apps, schema_editor):
    """Technicians whose account was deleted before files could be deleted: they are already gone for the owner."""
    Employee = apps.get_model('payroll', 'Employee')
    Employee.objects.filter(user__username__startswith='#deleted-').update(deleted_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [('payroll', '0002_employee_deleted_at')]
    operations = [migrations.RunPython(mark, migrations.RunPython.noop)]
