from qa import *
from apps.accounts.models import LoginFailure
print('cleared', LoginFailure.objects.all().delete()[0])
