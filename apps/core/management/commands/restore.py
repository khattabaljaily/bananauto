"""Restore a backup made by ``manage.py backup``.

    python manage.py restore backups/banan-20261129-031500.json.gz --yes
    python manage.py restore backups/banan-....json.gz --yes --flush     # empty the database first (full restore)

Without --flush the rows in the backup are written over rows with the same id and everything else is left alone.
Refuses to run without --yes: this changes data.
"""
import tarfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Load a database backup (and its media files if present).'

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--yes', action='store_true', help='confirm that you want to overwrite data')
        parser.add_argument('--flush', action='store_true', help='delete all rows before loading')

    def handle(self, *args, **opts):
        path = Path(opts['file'])
        if not path.is_file():
            raise CommandError(f'No such backup: {path}')
        if not opts['yes']:
            raise CommandError('This overwrites data in the current database. Re-run with --yes to confirm.')
        if opts['flush']:
            call_command('flush', '--noinput', verbosity=0)
        call_command('loaddata', str(path), verbosity=0)
        self.stdout.write(self.style.SUCCESS(f'database restored from {path.name}'))
        media_file = path.with_name(path.name.replace('.json.gz', '.media.tar.gz'))
        if media_file.is_file():
            with tarfile.open(media_file) as tar:
                tar.extractall(Path(settings.MEDIA_ROOT).parent, filter='data')  # 'data' blocks paths outside the target
            self.stdout.write(self.style.SUCCESS(f'media restored from {media_file.name}'))
