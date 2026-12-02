from kt_live import *   # noqa
LOGGING = {'version': 1, 'disable_existing_loggers': False, 'handlers': {'c': {'class': 'logging.StreamHandler'}},
           'loggers': {'django.request': {'handlers': ['c'], 'level': 'ERROR'}}}
