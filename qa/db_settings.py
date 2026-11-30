from qa_settings import *   # noqa
DATABASES['default']['NAME'] = 'test_' + DATABASES['default']['NAME']
