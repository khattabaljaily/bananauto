"""Old data → the new stock model.

* Lines of purchase orders that were already received count as fully received (partial receiving is new).
* A part whose quantity is not explained by its movements (parts typed in with a starting quantity, or edited
  directly before every change became a movement) gets an "opening balance" movement dated just before its first
  movement, so the item card adds up from day one.
"""
from datetime import timedelta

from django.db import migrations
from django.db.models import F, Sum


def forward(apps, schema_editor):
    Part, Move, Line = (apps.get_model('inventory', n) for n in ('Part', 'StockMovement', 'PurchaseLine'))
    Line.objects.filter(po__status='received').update(received=F('quantity'))
    for p in Part.objects.all():
        total = Move.objects.filter(part=p).aggregate(s=Sum('delta'))['s'] or 0
        gap = p.quantity - total
        if gap == 0:
            continue
        first = Move.objects.filter(part=p).order_by('created_at', 'id').first()
        m = Move.objects.create(part=p, delta=gap, balance_after=gap, reason='opening', unit_cost=p.cost)
        if first:
            Move.objects.filter(pk=m.pk).update(created_at=first.created_at - timedelta(seconds=1))


class Migration(migrations.Migration):
    dependencies = [('inventory', '0004_stock_movements_units_counts')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
