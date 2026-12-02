"""Every uploaded picture is re-encoded before it is saved (Khattab Test KT-08).

A photo straight from a phone carries its metadata (GPS position, device, time) and anything appended after the image
data travels with it. Re-encoding with Pillow keeps the picture only: orientation is applied, metadata is dropped, a
tail of other bytes disappears. One signal covers every ImageField of every model, today's and future ones.
"""
import io
import logging
import os

from django.core.files.base import ContentFile
from django.db.models import ImageField
from django.db.models.signals import pre_save
from PIL import Image, ImageOps

log = logging.getLogger(__name__)
FORMATS = {'JPEG': ('JPEG', {'quality': 88, 'optimize': True}), 'PNG': ('PNG', {'optimize': True}),
           'WEBP': ('WEBP', {'quality': 88}), 'GIF': ('PNG', {}), 'MPO': ('JPEG', {'quality': 88, 'optimize': True})}


def reencode(data):
    """Bytes of a clean copy of the image in ``data`` and its file extension, or None when it is not a picture."""
    try:
        im = Image.open(io.BytesIO(data))
        fmt = im.format
        im = ImageOps.exif_transpose(im)        # the picture stays the right way up once the EXIF tag is gone
    except Exception:
        return None
    target, opts = FORMATS.get(fmt, ('PNG', {}))
    if target == 'JPEG' and im.mode not in ('RGB', 'L'):
        im = im.convert('RGB')
    out = io.BytesIO()
    im.save(out, target, **opts)                # no exif=, no icc/text chunks: metadata is not carried over
    return out.getvalue(), {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}[target]


def clean_uploaded_images(sender, instance, **kwargs):
    for field in sender._meta.concrete_fields:
        if not isinstance(field, ImageField):
            continue
        f = getattr(instance, field.attname)
        if not f or getattr(f, '_committed', True):
            continue                            # nothing new on this field
        f.seek(0)
        clean = reencode(f.read())
        if clean is None:
            f.seek(0)
            continue                            # the form already refused non-images; never lose a file here
        data, ext = clean
        name = os.path.splitext(os.path.basename(f.name))[0] + ext
        f.file = ContentFile(data, name=name)
        f.name = name


def connect():
    pre_save.connect(clean_uploaded_images, dispatch_uid='core.clean_uploaded_images')
