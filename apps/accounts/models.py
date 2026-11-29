from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    ROLES = [('owner', _('مالك')), ('advisor', _('مستقبِل')), ('technician', _('فني'))]
    workshop = models.ForeignKey('core.Workshop', null=True, blank=True,
                                 on_delete=models.CASCADE, related_name='users')
    role = models.CharField(_('الدور'), max_length=12, choices=ROLES, default='owner')
    phone = models.CharField(_('الهاتف'), max_length=30, blank=True)
    # Platform staff: no workshop, not a superuser, and the console sections they may open (see apps/console/perms.py).
    platform_perms = models.JSONField(_('صلاحيات المنصة'), default=list, blank=True)

    @property
    def is_platform_staff(self):
        return self.is_active and self.workshop_id is None and (self.is_superuser or bool(self.platform_perms))

    def has_platform_perm(self, perm):
        return self.is_superuser or (self.is_platform_staff and perm in (self.platform_perms or []))

    def display_name(self):
        return self.get_full_name() or self.username
