from django.core.management.base import BaseCommand

from apps.core.models import Workshop
from apps.finance.services import sync_workshop


class Command(BaseCommand):
    help = 'Post / correct ledger entries for every money document (idempotent; run after deploying the finance app).'

    def add_arguments(self, parser):
        parser.add_argument('--workshop', type=int, help='only this workshop id')

    def handle(self, *args, **opts):
        qs = Workshop.objects.all()
        if opts['workshop']:
            qs = qs.filter(pk=opts['workshop'])
        for ws in qs:
            n = sync_workshop(ws.pk)
            self.stdout.write(f'{ws.pk} {ws.name}: {n} document(s) posted or corrected')
