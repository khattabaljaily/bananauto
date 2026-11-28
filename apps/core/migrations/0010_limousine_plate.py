from django.db import migrations


def limo(apps, schema_editor):
    """Limousine: white plate, two side cells (ليموزين / LIMO.), «قطر» above the number — from the owner's photo."""
    PlateStyle = apps.get_model('core', 'PlateStyle')
    PlateStyle.objects.filter(code='limousine').update(
        layout='panel', bg_color='#ffffff', text_color='#111111', border_color='#2b2b2b', show_band=False,
        label_ar='قطـر', label_en='', side_ar='ليموزين', side_en='LIMO.', verified=True, is_active=True)


class Migration(migrations.Migration):
    dependencies = [('core', '0009_black_plates')]
    operations = [migrations.RunPython(limo, migrations.RunPython.noop)]
