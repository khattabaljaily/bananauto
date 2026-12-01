"""Database + uploaded files backup.

    python manage.py backup                 # -> backups/banan-YYYYmmdd-HHMMSS.json.gz (+ .media.tar.gz)
    python manage.py backup --keep 14       # keep the 14 newest sets, delete older ones

Database-agnostic (uses dumpdata), so it works for SQLite and MySQL. Schedule it with cron on the server; restore with
``manage.py restore``. Backups hold customer data: keep the folder private and copy it off the machine.
"""
import tarfile
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.uploads import private_root


class Command(BaseCommand):
    help = 'Dump the database (and media files) into a timestamped backup set.'

    def add_arguments(self, parser):
        parser.add_argument('--dir', default=str(settings.BASE_DIR / 'backups'), help='where to write backups')
        parser.add_argument('--keep', type=int, default=0, help='keep only the newest N sets (0 = keep all)')
        parser.add_argument('--no-media', action='store_true', help='skip the uploaded files')

    def _tidy(self):
        """Rows that only matter for a short while: carried-out form keys and wrong-password records."""
        from apps.accounts.models import LoginFailure
        from apps.core.models import FormToken
        now = timezone.now()
        FormToken.objects.filter(created_at__lt=now - timedelta(days=30)).delete()
        LoginFailure.objects.filter(at__lt=now - timedelta(days=7)).delete()

    def handle(self, *args, **opts):
        out = Path(opts['dir'])
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        db_file = out / f'banan-{stamp}.json.gz'
        call_command('dumpdata', '--natural-foreign', '--natural-primary', '-e', 'contenttypes', '-e', 'auth.permission',
                     '-e', 'sessions', '-e', 'admin.logentry', output=str(db_file), verbosity=0)
        self.stdout.write(f'database: {db_file} ({db_file.stat().st_size // 1024} KB)')
        media = Path(settings.MEDIA_ROOT)
        folders = [(f, name) for f, name in ((media, 'media'), (private_root(), 'media_private'))
                   if f.is_dir() and any(f.iterdir())]
        if not opts['no_media'] and folders:
            media_file = out / f'banan-{stamp}.media.tar.gz'
            with tarfile.open(media_file, 'w:gz') as tar:
                for folder, name in folders:
                    tar.add(folder, arcname=name)
            self.stdout.write(f'media:    {media_file} ({media_file.stat().st_size // 1024} KB)')
        self._tidy()
        keep = opts['keep']
        if keep > 0:
            sets = sorted(out.glob('banan-*.json.gz'), reverse=True)
            for old in sets[keep:]:
                old.unlink()
                old.with_name(old.name.replace('.json.gz', '.media.tar.gz')).unlink(missing_ok=True)
                self.stdout.write(f'removed old backup {old.name}')
