"""Static links carry a fingerprint of the file's content (app.css?v=3f2a9c1b04), so a changed file gets a new address and
neither the browser nor Cloudflare can keep serving the old copy. Nobody has to bump a version number by hand."""
import hashlib
import os

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage

_cache = {}  # path -> (mtime, fingerprint)


def _fingerprint(path):
    try:
        mtime = os.stat(path).st_mtime_ns
        if _cache.get(path, (None,))[0] != mtime:
            with open(path, 'rb') as fh:
                _cache[path] = (mtime, hashlib.md5(fh.read(), usedforsecurity=False).hexdigest()[:10])
    except OSError:
        return ''
    return _cache[path][1]


class FingerprintStaticStorage(StaticFilesStorage):
    def url(self, name):
        url = super().url(name)
        # the source file where there is one; the collected copy otherwise
        path = finders.find(name) or (self.location and os.path.join(self.location, name))
        mark = _fingerprint(path) if path and '?' not in url else ''
        return f'{url}?v={mark}' if mark else url
