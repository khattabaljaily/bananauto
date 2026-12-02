from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = 'apps.core'

    def ready(self):
        from . import images
        images.connect()            # every uploaded picture is re-encoded (no GPS, nothing appended)
