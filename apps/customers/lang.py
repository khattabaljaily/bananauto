"""Saved language of the customer behind each kind of public link."""
from .models import Vehicle


def by_vehicle_token(token, **kwargs):
    return Vehicle.objects.filter(token=token).values_list('customer__language', flat=True).first()
