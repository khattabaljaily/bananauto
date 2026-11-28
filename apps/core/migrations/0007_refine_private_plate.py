from django.db import migrations


def refine(apps, schema_editor):
    """Private plate matched against the owner's photos of real plates (dark wine band, calligraphic Qatar word)."""
    PlateStyle = apps.get_model('core', 'PlateStyle')
    PlateStyle.objects.filter(code='private').update(band_color='#651c2a', border_color='#1a1a1a', label_ar='قطـر')


class Migration(migrations.Migration):
    dependencies = [('core', '0006_seed_plate_styles')]
    operations = [migrations.RunPython(refine, migrations.RunPython.noop)]
