from django.db import migrations


def black(apps, schema_editor):
    """Public transport and trucks: black plate, white embossed text (from the owner's photo of a real plate)."""
    PlateStyle = apps.get_model('core', 'PlateStyle')
    PlateStyle.objects.filter(code__in=['bus', 'truck']).update(
        layout='block', bg_color='#0d0d0d', text_color='#ffffff', border_color='#e6e6e6', show_band=True,
        band_text='QATAR', label_ar='قطـر', verified=True, is_active=True)


class Migration(migrations.Migration):
    dependencies = [('core', '0008_alter_platestyle_layout')]
    operations = [migrations.RunPython(black, migrations.RunPython.noop)]
