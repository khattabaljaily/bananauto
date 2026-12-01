from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('workorders', '0012_copy_technicians')]
    operations = [migrations.RemoveField(model_name='workorder', name='technician')]
