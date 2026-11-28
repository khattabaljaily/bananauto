from django.db import migrations

# verified=True only for looks confirmed from photographs of real plates; the rest are placeholders the platform owner must review.
STYLES = [
    dict(code='private', name_ar='خصوصي', layout='single', bg_color='#ffffff', text_color='#111111', border_color='#1b1d22',
         show_band=True, band_color='#8a1538', band_zigzag=True, band_text='QATAR', label_ar='قطر', verified=True, is_active=True, position=1),
    dict(code='taxi', name_ar='أجرة (تاكسي)', layout='panel', bg_color='#ffffff', text_color='#111111', border_color='#3a3a3a',
         show_band=False, label_ar='', side_ar='قطر أجرة', side_en='QATAR TAXI', verified=True, is_active=True, position=2),
    dict(code='police', name_ar='شرطة', layout='stacked', bg_color='#3a90d4', text_color='#ffffff', border_color='#ffffff',
         show_band=False, label_ar='قطر', side_ar='شرطة', verified=True, is_active=True, position=3),
    dict(code='export', name_ar='تصدير', layout='panel', bg_color='#f08c28', text_color='#1a1a1a', border_color='#7a4a10',
         show_band=False, label_ar='قطر', label_en='QATAR', side_ar='تصدير', side_en='EXPORT', verified=True, is_active=True, position=4),
    dict(code='commercial', name_ar='نقل تجاري خاص', layout='single', bg_color='#151515', text_color='#f2f2f2', border_color='#8a8a8a',
         show_band=False, label_ar='قطر', verified=False, is_active=False, position=5),
    dict(code='bus', name_ar='نقل عام (حافلات)', layout='single', bg_color='#ffffff', text_color='#111111', border_color='#1b1d22',
         show_band=True, band_color='#8a1538', band_zigzag=False, band_text='QATAR', label_ar='قطر', verified=False, is_active=False, position=6),
    dict(code='limousine', name_ar='ليموزين', layout='single', show_band=False, verified=False, is_active=False, position=7),
    dict(code='truck', name_ar='شاحنة / نقل ثقيل', layout='single', show_band=False, verified=False, is_active=False, position=8),
    dict(code='diplomatic', name_ar='دبلوماسي', layout='single', show_band=False, verified=False, is_active=False, position=9),
    dict(code='government', name_ar='حكومي', layout='single', show_band=False, verified=False, is_active=False, position=10),
]


def seed(apps, schema_editor):
    PlateStyle = apps.get_model('core', 'PlateStyle')
    for s in STYLES:
        PlateStyle.objects.get_or_create(code=s['code'], defaults=s)


class Migration(migrations.Migration):
    dependencies = [('core', '0005_platestyle')]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
