from qa_settings import *   # noqa
DATABASES['default']['NAME'] = 'test_' + DATABASES['default']['NAME'] + '_restore'
MEDIA_ROOT = '/tmp/ba_qa/restored/media'
