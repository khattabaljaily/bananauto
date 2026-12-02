"""
BananAuto – Auto Workshop Management System
Secrets are loaded from secrets.json (never commit it).
"""
import json
import sys
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRETS_FILE = BASE_DIR / 'secrets.json'


def load_secrets():
    try:
        with SECRETS_FILE.open(encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError as exc:
        raise ImproperlyConfigured('Create secrets.json in project root (see secrets.example.json)') from exc


creds = load_secrets()


def get_secret(key, default=None):
    if key in creds:
        return creds[key]
    if default is not None:
        return default
    raise ImproperlyConfigured(f'Missing "{key}" in secrets.json')


SECRET_KEY = get_secret('SECRET_KEY')
DEBUG = get_secret('DEBUG', False)
ALLOWED_HOSTS = get_secret('ALLOWED_HOSTS', [])


def _build_default_csrf_trusted_origins(hosts):
    trusted_origins = []
    for host in hosts:
        host = str(host).strip()
        if not host or host == '*':
            continue
        if '://' in host:
            trusted_origins.append(host)
            continue
        trusted_origins.append(f'https://{host}')
        trusted_origins.append(f'http://{host}')
    return list(dict.fromkeys(trusted_origins))


CSRF_TRUSTED_ORIGINS = get_secret(
    'CSRF_TRUSTED_ORIGINS',
    _build_default_csrf_trusted_origins(ALLOWED_HOSTS),
)

BEHIND_PROXY = bool(get_secret('USE_REVERSE_PROXY_SSL_HEADER', False))
if BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    # HTTPS only (nginx also redirects); HSTS for this host only, not its subdomains
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = int(get_secret('SECURE_HSTS_SECONDS', 31536000))
    # owner decision 2026-12-02: the rule covers the sub-domains too, so every sub-domain of the site must serve HTTPS.
    # (No "preload": that list cannot be undone quickly.)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = bool(get_secret('SECURE_HSTS_INCLUDE_SUBDOMAINS', True))

# The visitor's address, for sign-in limits and public-form limits. Only a header that OUR nginx writes may be trusted
# (production: "HTTP_X_REAL_IP", which nginx sets from $remote_addr after resolving Cloudflare with real_ip). Headers the
# client can send itself (CF-Connecting-IP, X-Forwarded-For) are never read directly. Empty = REMOTE_ADDR.
CLIENT_IP_HEADER = get_secret('CLIENT_IP_HEADER', '')

# Production is HTTPS-only, so never send the session or CSRF cookie over plain HTTP.
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

INSTALLED_APPS = [
    'whitenoise.runserver_nostatic',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'django.forms',
    'apps.core',
    'apps.accounts',
    'apps.customers',
    'apps.workorders',
    'apps.billing',
    'apps.inventory',
    'apps.reports',
    'apps.roadside',
    'apps.finance',
    'apps.payroll',
    'apps.console',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'apps.core.digits.WesternDigitsMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'apps.core.middleware.WorkshopMiddleware',
    'apps.console.middleware.PlatformRulesMiddleware',
    'apps.finance.middleware.CurrentUserMiddleware',
    'apps.core.security.SecurityHeadersMiddleware',
    'apps.core.guard.WriteGuardMiddleware',   # last: it wraps the view itself
]

ROOT_URLCONF = 'PROJECT.urls'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'builtins': ['apps.core.templatetags.money'], 'context_processors': [
        'django.template.context_processors.debug',
        'django.template.context_processors.request',
        'django.template.context_processors.i18n',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
        'apps.core.context.plates',
        'apps.core.context.nav_counts',
        'apps.core.context.alerts_unread',
        'apps.core.context.workshop_perms',
        'apps.console.context.console',
    ]},
}]

# Widgets render through the project templates too (custom file drop zone).
FORM_RENDERER = 'django.forms.renderers.TemplatesSetting'

WSGI_APPLICATION = 'PROJECT.wsgi.application'

DATABASE_CONFIG = get_secret('DATABASE')
if DATABASE_CONFIG.get('ENGINE', 'django.db.backends.sqlite3') == 'django.db.backends.sqlite3':
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / DATABASE_CONFIG.get('NAME', 'db.sqlite3'),
    }}
else:
    DATABASES = {'default': {
        'ENGINE': DATABASE_CONFIG['ENGINE'],
        'NAME': DATABASE_CONFIG.get('NAME', 'bananauto'),
        'USER': DATABASE_CONFIG.get('USER', 'root'),
        'PASSWORD': DATABASE_CONFIG.get('PASSWORD', ''),
        'HOST': DATABASE_CONFIG.get('HOST', 'localhost'),
        'PORT': DATABASE_CONFIG.get('PORT', '3306'),
        'OPTIONS': {'charset': 'utf8mb4'} if 'mysql' in DATABASE_CONFIG['ENGINE'] else {},
        # keep a connection for a minute and check it before reuse (a dropped one is reopened, not a 500)
        'CONN_MAX_AGE': 60,
        'CONN_HEALTH_CHECKS': True,
    }}

AUTH_USER_MODEL = 'accounts.User'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = get_secret('LANGUAGE_CODE', 'ar')
LANGUAGES = [('ar', 'العربية'), ('en', 'English')]
LOCALE_PATHS = [BASE_DIR / 'locale']
LANGUAGE_COOKIE_NAME = 'bananauto_lang'
LANGUAGE_COOKIE_AGE = 86400 * 365
TIME_ZONE = get_secret('TIME_ZONE', 'Asia/Qatar')
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
            'staticfiles': {'BACKEND': 'apps.core.storage.FingerprintStaticStorage'}}
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'
SESSION_COOKIE_NAME = 'bananauto_session'
# A sign-in lasts one working day (owner decision 2026-12-02), then asks again; a lost phone or a shared PC stops being
# a month-long open door. secrets.json "SESSION_HOURS" changes it.
SESSION_COOKIE_AGE = int(get_secret('SESSION_HOURS', 12)) * 3600
CSRF_FAILURE_VIEW = 'apps.core.error_pages.csrf_failure'

# One cache for every worker process (sign-in and public-form limits, one AI request at a time per workshop).
# The default in-memory cache is per process, so with 3 gunicorn workers every limit was three times looser.
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
                      'LOCATION': get_secret('CACHE_DIR', str(BASE_DIR / 'var' / 'cache'))}}
if 'test' in sys.argv:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

# Security headers the app adds to every response (apps/core/security.py). Inline <script> blocks are still used by the
# templates, hence 'unsafe-inline'; everything else is limited to this site and the map tiles.
CONTENT_SECURITY_POLICY = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                           "img-src 'self' data: blob: https://tile.openstreetmap.org; font-src 'self' data:; "
                           "connect-src 'self'; worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
                           "base-uri 'self'; form-action 'self'; object-src 'none'")
PERMISSIONS_POLICY = 'camera=(self), microphone=(self), geolocation=(self), payment=(), usb=(), interest-cohort=()'

# The Django admin answers at a private address in production (secrets.json "ADMIN_URL"), not the /admin/ bots try.
ADMIN_URL = get_secret('ADMIN_URL', 'admin/')

# Where the nightly backup is copied OFF this server (rsync target or a folder on another disk); see manage.py backup.
BACKUP_COPY_TO = get_secret('BACKUP_COPY_TO', '')

# Errors are written to a file and the console (journal); without this a 500 in production left no trace at all.
LOG_DIR = Path(get_secret('LOG_DIR', str(BASE_DIR / 'logs')))
LOG_DIR.mkdir(parents=True, exist_ok=True)
ADMINS = [tuple(a) for a in get_secret('ADMINS', [])]
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'plain': {'format': '%(asctime)s %(levelname)s %(name)s %(message)s'}},
    'handlers': {
        'errors': {'class': 'logging.handlers.RotatingFileHandler', 'filename': str(LOG_DIR / 'errors.log'),
                   'maxBytes': 5 * 1024 * 1024, 'backupCount': 5, 'level': 'WARNING', 'formatter': 'plain',
                   'encoding': 'utf-8'},
        'console': {'class': 'logging.StreamHandler', 'level': 'WARNING', 'formatter': 'plain'},
        'mail_admins': {'class': 'django.utils.log.AdminEmailHandler', 'level': 'ERROR'},
    },
    'loggers': {
        'django.request': {'handlers': ['errors', 'console', 'mail_admins'], 'level': 'ERROR', 'propagate': False},
        'django.security': {'handlers': ['errors', 'console'], 'level': 'WARNING', 'propagate': False},
        'apps': {'handlers': ['errors', 'console'], 'level': 'WARNING', 'propagate': False},
    },
}
if 'test' in sys.argv:      # tests trigger errors on purpose: keep them out of the real log file and mailbox
    LOGGING['handlers']['errors'] = LOGGING['handlers']['mail_admins'] = {'class': 'logging.NullHandler'}

# ── Email (same layout as Banan Platform: one SMTP account per sender) ──
_email_cfg = get_secret('EMAIL', {})
_email_noreply = _email_cfg.get('NOREPLY', {})
EMAIL_BACKEND = _email_cfg.get('EMAIL_BACKEND') or 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = _email_noreply.get('HOST', '')
EMAIL_PORT = int(_email_noreply.get('PORT', 465))
EMAIL_HOST_USER = _email_noreply.get('USER', '')
EMAIL_HOST_PASSWORD = _email_noreply.get('PASSWORD', '')
EMAIL_USE_SSL = str(_email_cfg.get('EMAIL_USE_SSL', 'True')).lower() == 'true'
EMAIL_USE_TLS = False
EMAIL_TIMEOUT = 10   # a slow mail server must not hold a page for minutes
SITE_URL = get_secret('SITE_URL', 'http://127.0.0.1:8000')
DEFAULT_FROM_EMAIL = f"{_email_cfg.get('FROM_NAME') or 'Banan Auto'} <{EMAIL_HOST_USER}>"
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# Locally, without an SMTP password, print e-mails (e.g. password-reset links) to the server console.
if DEBUG and not EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
EMAIL_ACCOUNTS = {k: _email_cfg[k] for k in ('INFO', 'NOREPLY', 'SUPPORT') if k in _email_cfg}

# ── AI diagnosis ─────────────────────────────────────────────────
# Keys live in secrets.json, never in this file. Without a key the feature is disabled.
# AI_TEXT_PROVIDER picks who answers the text-only features (diagnosis, OBD codes, the customer message):
# "anthropic" (Claude) or "deepseek". Features that read images (photo analysis, licence plate reading) always use Claude.
AI_TEXT_PROVIDER = get_secret('AI_TEXT_PROVIDER', 'anthropic')
DEEPSEEK_API_KEY = get_secret('DEEPSEEK_API_KEY', '')
DEEPSEEK_MODEL = get_secret('DEEPSEEK_MODEL', 'deepseek-chat')
DEEPSEEK_BASE_URL = get_secret('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
ANTHROPIC_API_KEY = get_secret('ANTHROPIC_API_KEY', '')
AI_MODEL = get_secret('AI_MODEL', 'claude-opus-5-5')
AI_EFFORT = get_secret('AI_EFFORT', 'medium')

if 'test' in sys.argv:    # tests never depend on (or spend) the developer's own AI keys; each test sets what it needs
    AI_TEXT_PROVIDER, DEEPSEEK_API_KEY, ANTHROPIC_API_KEY = 'anthropic', '', ''

# Estimated AI price in USD per million tokens (input, output) for the platform cost report — update with the model.
AI_PRICE_PER_MTOK = (4.0, 20.0)       # Claude
AI_PRICE_DEEPSEEK = (0.3, 1.2)        # DeepSeek (estimate; update from their price list)
