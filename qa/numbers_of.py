"""Every row count, every money/stock figure and every audit of the database named by the settings module."""
import os, sys, json, hashlib
sys.path[:0] = ['/tmp/ba_qa', '/home/khattab/LocalServer/banan/projects/bananauto']
os.environ['DJANGO_SETTINGS_MODULE'] = sys.argv[1]
import django; django.setup()
from django.apps import apps
from django.db import connection
if len(sys.argv) > 3:   # create the empty database
    name = connection.settings_dict['NAME']; assert name.startswith('test_') and name.endswith('_restore')
    with connection._nodb_cursor() as c: c.execute(f'DROP DATABASE IF EXISTS `{name}`'); c.execute(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4')
    sys.exit()
from django.db.models import Sum, DecimalField
from apps.core.models import Workshop
from apps.finance.management.commands.audit_books import audit
out = {}
for m in apps.get_models():
    if m._meta.app_label in ('contenttypes','sessions','admin') or m.__name__ == 'Permission': continue
    out[m._meta.label] = {'rows': m.objects.count()}
    for f in m._meta.fields:
        if isinstance(f, DecimalField): out[m._meta.label][f.name] = str((m.objects.aggregate(s=Sum(f.name))['s'] or 0))
for w in Workshop.objects.order_by('pk'):
    p, warn = audit(w); out[f'audit {w.pk}'] = [str(x) for x in p]
json.dump(out, open(sys.argv[2], 'w'), indent=1, sort_keys=True)
print('models', len(out), 'rows', sum(v['rows'] for v in out.values() if isinstance(v, dict)), 'audit problems', sum(len(v) for v in out.values() if isinstance(v, list)))
