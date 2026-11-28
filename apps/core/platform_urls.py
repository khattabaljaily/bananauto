from django.urls import path
from . import platform_views as v

app_name = 'platform'
urlpatterns = [
    path('', v.home, name='home'),
    path('plates/', v.plates, name='plates'),
    path('plates/new/', v.plate_edit, name='plate_new'),
    path('plates/preview/', v.plate_preview, name='plate_preview'),
    path('plates/<int:pk>/', v.plate_edit, name='plate_edit'),
    path('plates/<int:pk>/toggle/', v.plate_toggle, name='plate_toggle'),
    path('workshops/<int:pk>/', v.workshop_detail, name='workshop'),
    path('workshops/<int:pk>/toggle/', v.workshop_toggle, name='toggle'),
    path('workshops/<int:pk>/extend/', v.workshop_extend, name='extend'),
]
