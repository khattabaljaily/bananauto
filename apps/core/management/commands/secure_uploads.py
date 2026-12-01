"""Move files uploaded before random names to where new uploads go.

    python manage.py secure_uploads            # only lists what would change
    python manage.py secure_uploads --apply    # does it (take a backup first: manage.py backup)

Signatures leave media/ for media_private/; order photos and support pictures get random names. Safe to run again.
"""
import re

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand

from apps.console.models import TicketMessage
from apps.core.uploads import order_photo_path, signature_path, support_path
from apps.workorders.models import OrderPhoto, Signature

RANDOM = re.compile(r'(^|/)[0-9a-f]{32}(\.[a-z0-9]+)?$')


class Command(BaseCommand):
    help = 'Give old uploads unguessable names and take signatures out of the public folder.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='make the changes')

    def handle(self, *args, **opts):
        totals = {'done': 0, 'missing': 0}
        for model, make_name in ((Signature, signature_path), (OrderPhoto, order_photo_path), (TicketMessage, support_path)):
            for row in model.objects.exclude(image='').iterator():
                old, target = row.image.name, row.image.storage
                private = model is Signature
                if RANDOM.search(old) and (not private or target.exists(old)):
                    continue
                if not default_storage.exists(old):
                    totals['missing'] += 1
                    self.stdout.write(f'missing file: {model.__name__} #{row.pk} {old}')
                    continue
                totals['done'] += 1
                if not opts['apply']:
                    continue
                with default_storage.open(old, 'rb') as fh:
                    new = target.save(make_name(row, old), fh)
                model.objects.filter(pk=row.pk).update(image=new)     # the old copy goes only after the row points away
                default_storage.delete(old)
        verb = 'moved' if opts['apply'] else 'would move'
        self.stdout.write(self.style.SUCCESS(f"{verb}: {totals['done']} · missing: {totals['missing']}"))
