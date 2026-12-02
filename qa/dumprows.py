import json, sys
import django; django.setup()
from django.apps import apps
out = {}
for lab in sys.argv[2].split(','):
    m = apps.get_model(lab); out[lab] = [{k: str(v) for k, v in r.items()} for r in m._base_manager.order_by('pk').values()]
json.dump(out, open(sys.argv[1], 'w'))
