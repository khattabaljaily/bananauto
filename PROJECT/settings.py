"""
BananAuto – Auto Workshop Management System
Secrets are loaded from secrets.json (never commit it).
"""
import json
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRETS_FILE = BASE_DIR / 'secrets.json'

try:
    with SECRETS_FILE.open(encoding='utf-8') as f:
        creds = json.load(f)
except FileNotFoundError as exc:
    raise ImproperlyConfigured('Create secrets.json in project root (see secrets.example.json)') from exc


def get_secret(key, default=None):
    if key in creds:
        return creds[key]
    if default is not None:
        return default
    raise ImproperlyConfigured(f'Missing "{key}" in secrets.json')


SECRET_KEY = get_secret('SECRET_KEY')
DEBUG = get_secret('DEBUG', False)
ALLOWED_HOSTS = get_secret('ALLOWED_HOSTS', ['localhost', '127.0.0.1'])

INSTALLED_APPS = [
    'whitenoise.runserver_nostatic',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'apps.core',
    'apps.accounts',
    'apps.customers',
    'apps.workorders',
    'apps.billing',
    'apps.inventory',
    'apps.reports',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'apps.core.middleware.WorkshopMiddleware',
]

ROOT_URLCONF = 'PROJECT.urls'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'builtins': ['apps.core.templatetags.money'], 'context_processors': [
        'django.template.context_processors.debug',
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
        'apps.core.context.plates',
        'apps.core.context.nav_counts',
    ]},
}]

WSGI_APPLICATION = 'PROJECT.wsgi.application'

_db = get_secret('DATABASE')
if _db.get('ENGINE') == 'django.db.backends.sqlite3':
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / _db.get('NAME', 'db.sqlite3'),
    }}
else:
    DATABASES = {'default': _db}

AUTH_USER_MODEL = 'accounts.User'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 6}},
]

LANGUAGE_CODE = 'ar'
TIME_ZONE = 'Asia/Qatar'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'
SESSION_COOKIE_NAME = 'bananauto_session'
SESSION_COOKIE_AGE = 86400 * 30

# ── AI diagnosis (Claude) ────────────────────────────────────────
# The key lives in secrets.json, never in this file. Without it the feature is disabled.
ANTHROPIC_API_KEY = get_secret('ANTHROPIC_API_KEY', '')
AI_MODEL = get_secret('AI_MODEL', 'claude-opus-5-5')
AI_EFFORT = get_secret('AI_EFFORT', 'medium')

# Estimated AI price in USD per million tokens (input, output) for the platform cost report — update with the model.
AI_PRICE_PER_MTOK = (4.0, 20.0)
