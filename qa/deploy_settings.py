from PROJECT.settings import *  # noqa
import json
ex = json.load(open('/home/khattab/LocalServer/banan/projects/bananauto/deploy/secrets.production.example.json'))
DEBUG = False
ALLOWED_HOSTS = ex.get('ALLOWED_HOSTS', [])
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
if ex.get('USE_REVERSE_PROXY_SSL_HEADER'): SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
