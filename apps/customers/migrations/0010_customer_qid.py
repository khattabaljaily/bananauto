from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('customers', '0009_customer_language')]
    operations = [
        migrations.AddField(
            model_name='customer', name='qid',
            field=models.CharField(blank=True, db_index=True, max_length=15, verbose_name='الرقم الشخصي (QID)'),
        ),
    ]
