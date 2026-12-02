"""row count + hash of every table, money totals, files: identical before backup and after restore."""
import hashlib, json, os, sys
import django; django.setup()
from django.apps import apps
from django.conf import settings
from apps.core.uploads import private_root
out = {}
for m in apps.get_models():
    if not m._meta.managed or m._meta.label in ('sessions.Session',): continue
    rows = list(m._base_manager.order_by('pk').values())
    out[m._meta.label] = [len(rows), hashlib.md5(json.dumps(rows, default=str, sort_keys=True).encode()).hexdigest()]
files = {}
for root in (settings.MEDIA_ROOT, str(private_root())):
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f); files[os.path.relpath(p, os.path.dirname(root))] = hashlib.md5(open(p, 'rb').read()).hexdigest()
out['_files'] = [len(files), hashlib.md5(json.dumps(sorted(files.items())).encode()).hexdigest()]
json.dump(out, open(sys.argv[1], 'w'), indent=0); print(sys.argv[1], 'tables', len(out) - 1, 'rows', sum(v[0] for k, v in out.items() if k != '_files'), 'files', out['_files'][0])
