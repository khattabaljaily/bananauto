"""Database + uploaded files backup.

    python manage.py backup                 # -> backups/banan-YYYYmmdd-HHMMSS.json.gz (+ .media.tar.gz)
    python manage.py backup --keep 14       # keep the 14 newest sets, delete older ones
    python manage.py backup --copy-to user@host:/backups/bananauto/   # and copy the new set OFF this server (rsync)

A copy off the server is what survives losing the server: set "BACKUP_COPY_TO" in secrets.json (an rsync target, or a
folder on another disk) and the nightly cron copies every new set there. A failed copy ends with exit status 1.

Database-agnostic (uses dumpdata), so it works for SQLite and MySQL. Schedule it with cron on the server; restore with
``manage.py restore``. Backups hold customer data: keep the folder private and copy it off the machine.
"""
import shutil
import subprocess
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
        parser.add_argument('--copy-to', default=getattr(settings, 'BACKUP_COPY_TO', ''),
                            help='rsync target (user@host:/path/) or a folder on another disk; default BACKUP_COPY_TO')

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
        made = [db_file]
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
            made.append(media_file)
        self._tidy()
        keep = opts['keep']
        if keep > 0:
            sets = sorted(out.glob('banan-*.json.gz'), reverse=True)
            for old in sets[keep:]:
                old.unlink()
                old.with_name(old.name.replace('.json.gz', '.media.tar.gz')).unlink(missing_ok=True)
                self.stdout.write(f'removed old backup {old.name}')
        if opts['copy_to']:
            self._copy_off(made, opts['copy_to'])
        else:
            # no second server yet (owner decision 2026-12-02): say so in every run so the risk is never forgotten
            self.stdout.write(self.style.WARNING('WARNING: no copy of this backup leaves the server (BACKUP_COPY_TO is empty).'))

    def _copy_off(self, files, target):
        """rsync for host:path targets, a plain copy for a local folder (a mounted second disk)."""
        from django.core.management.base import CommandError
        if ':' in target and not target.startswith('/'):
            result = subprocess.run(['rsync', '-a', '--timeout=300', *map(str, files), target],
                                    capture_output=True, text=True)
            if result.returncode:
                raise CommandError(f'copy off the server FAILED ({result.returncode}): {result.stderr.strip()[:300]}')
        else:
            dest = Path(target)
            if not dest.is_dir():
                raise CommandError(f'copy off the server FAILED: {dest} is not a folder')
            for f in files:
                shutil.copy2(f, dest / f.name)
        self.stdout.write(f'copied to {target}: {", ".join(f.name for f in files)}')
