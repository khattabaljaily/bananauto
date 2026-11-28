from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLES = [('owner', 'مالك'), ('advisor', 'مستقبِل'), ('technician', 'فني')]
    workshop = models.ForeignKey('core.Workshop', null=True, blank=True,
                                 on_delete=models.CASCADE, related_name='users')
    role = models.CharField('الدور', max_length=12, choices=ROLES, default='owner')
    phone = models.CharField('الهاتف', max_length=30, blank=True)

    def display_name(self):
        return self.get_full_name() or self.username
