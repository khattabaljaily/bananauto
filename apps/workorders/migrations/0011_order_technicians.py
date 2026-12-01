from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('workorders', '0010_order_approval'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name='OrderTechnician',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('task', models.CharField(blank=True, max_length=60, verbose_name='الجزء المسؤول عنه')),
                ('done_at', models.DateTimeField(blank=True, editable=False, null=True)),
                ('order', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='assignments', to='workorders.workorder')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='assignments', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['id'], 'unique_together': {('order', 'user')}},
        ),
        migrations.AddField(
            model_name='workorder',
            name='technicians',
            field=models.ManyToManyField(blank=True, related_name='+', through='workorders.OrderTechnician', to=settings.AUTH_USER_MODEL, verbose_name='الفنيون'),
        ),
        migrations.AddField(
            model_name='workorderitem',
            name='technician',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='الفني المنفّذ'),
        ),
    ]
