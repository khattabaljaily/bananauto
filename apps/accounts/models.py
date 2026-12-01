from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _

from .perms import default_perms


class User(AbstractUser):
    ROLES = [('owner', _('مالك')), ('admin', _('إداري')), ('advisor', _('موظف')), ('technician', _('فني'))]
    OFFICE_ROLES = ('admin', 'advisor')   # what they may do is ticked per person (apps/accounts/perms.py)
    workshop = models.ForeignKey('core.Workshop', null=True, blank=True,
                                 on_delete=models.CASCADE, related_name='users')
    role = models.CharField(_('الدور'), max_length=12, choices=ROLES, default='owner')
    phone = models.CharField(_('الهاتف'), max_length=30, blank=True)
    # Platform staff: no workshop, not a superuser, and the console sections they may open (see apps/console/perms.py).
    platform_perms = models.JSONField(_('صلاحيات المنصة'), default=list, blank=True)

    workshop_perms = models.JSONField(_('صلاحيات الورشة'), default=default_perms, blank=True)

    # '#' is not allowed in a typed username, so this prefix can only come from delete_account()
    DELETED_PREFIX = '#deleted-'

    def delete_account(self):
        """Gone for good as a sign-in, and its username is free again. The row stays so that old work orders,
        money entries and the activity log still show who did them."""
        self.first_name = self.display_name()[:150]
        self.last_name = ''
        self.username = f'{self.DELETED_PREFIX}{self.pk}'
        self.email = ''
        self.is_active = False
        self.set_unusable_password()
        self.save()

    @property
    def is_platform_staff(self):
        return self.is_active and self.workshop_id is None and (self.is_superuser or bool(self.platform_perms))

    def has_platform_perm(self, perm):
        return self.is_superuser or (self.is_platform_staff and perm in (self.platform_perms or []))

    def display_name(self):
        return self.get_full_name() or self.username


class LoginFailure(models.Model):
    """A wrong password. Too many in a short time and sign-in waits (apps/accounts/forms.py)."""
    username = models.CharField(max_length=150, db_index=True)
    ip = models.CharField(max_length=64, db_index=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
