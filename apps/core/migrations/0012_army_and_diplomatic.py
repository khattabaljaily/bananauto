from django.db import migrations, models


def apply(apps, schema_editor):
    """Army and diplomatic plates, from the images in the ROADPOL/LPGE Middle East plate guide (2023)."""
    PlateStyle = apps.get_model('core', 'PlateStyle')
    PlateStyle.objects.update_or_create(code='army', defaults=dict(
        name_ar='الجيش (القوات المسلحة)', layout='armed', bg_color='#c5b693', text_color='#0b5c46', border_color='#0b5c46',
        show_band=False, label_ar='القوات المسلحة القطرية', label_en='QAF', verified=True, is_active=True, position=11))
    PlateStyle.objects.filter(code='diplomatic').update(
        layout='diplomatic', bg_color='#ffffff', text_color='#d6301f', border_color='#d6301f', show_band=False,
        label_ar='قطر', label_en='QATAR', side_ar='هيئة سياسية', side_en='CD', verified=True, is_active=True)


class Migration(migrations.Migration):
    dependencies = [('core', '0011_alter_platestyle_layout')]
    operations = [
        # The army label is 22 characters: widen the column first (SQLite never enforced the old 20, MySQL does).
        migrations.AlterField('platestyle', 'label_ar', models.CharField(
            'الكلمة العربية (قطر)', max_length=40, default='قطر', blank=True)),
        migrations.RunPython(apply, migrations.RunPython.noop),
    ]
