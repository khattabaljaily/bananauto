from django.db import migrations


def forwards(apps, schema_editor):
    """The one technician each order had becomes the first member of its team."""
    WorkOrder = apps.get_model('workorders', 'WorkOrder')
    OrderTechnician = apps.get_model('workorders', 'OrderTechnician')
    rows = WorkOrder.objects.filter(technician__isnull=False).values_list('pk', 'technician_id')
    OrderTechnician.objects.bulk_create([OrderTechnician(order_id=o, user_id=u) for o, u in rows.iterator()],
                                        batch_size=500, ignore_conflicts=True)


def backwards(apps, schema_editor):
    WorkOrder = apps.get_model('workorders', 'WorkOrder')
    OrderTechnician = apps.get_model('workorders', 'OrderTechnician')
    for order_id, user_id in OrderTechnician.objects.order_by('-id').values_list('order_id', 'user_id').iterator():
        WorkOrder.objects.filter(pk=order_id).update(technician_id=user_id)   # the first one is written last


class Migration(migrations.Migration):
    dependencies = [('workorders', '0011_order_technicians')]
    operations = [migrations.RunPython(forwards, backwards)]
