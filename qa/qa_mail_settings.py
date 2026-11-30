from qa_settings import *   # noqa
EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'   # mail is written to files, nothing leaves the machine
EMAIL_FILE_PATH = '/tmp/ba_qa/mails'
SITE_URL = 'http://127.0.0.1:8765'
