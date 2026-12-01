"""Where uploaded files go, under names nobody can guess.

nginx serves ``media/`` to anyone who knows the address, so every upload gets a random name. Customer signatures do not
go there at all: they live next to it in ``media_private/``, which is never served directly; the app hands them out
after checking who asks (apps/workorders/views_files.py).
"""
import os
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils import timezone


def private_root():
    media = Path(settings.MEDIA_ROOT)
    return media.with_name(media.name + '_private')


class PrivateStorage(FileSystemStorage):
    """No public address; the folder follows MEDIA_ROOT, also when a test moves it."""

    @property
    def base_location(self):
        return str(private_root())

    @property
    def location(self):
        return os.path.abspath(self.base_location)


_private = PrivateStorage()


def private_storage():
    return _private


def random_name(folder, filename):
    ext = os.path.splitext(filename)[1].lower()
    return f'{folder}/{uuid.uuid4().hex}{ext if ext[1:].isalnum() and len(ext) <= 6 else ""}'


def order_photo_path(instance, filename):
    return random_name(f'orders/{timezone.localdate():%Y/%m}', filename)


def signature_path(instance, filename):
    return random_name(f'signatures/{timezone.localdate():%Y/%m}', filename)


def support_path(instance, filename):
    return random_name('support', filename)
