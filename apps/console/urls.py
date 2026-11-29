from django.urls import path

from apps.core import platform_views as plates
from . import views as v

app_name = 'platform'
urlpatterns = [
    path('', v.home, name='home'),
    path('workshops/', v.workshops, name='workshops'),
    path('workshops/new/', v.workshop_new, name='workshop_new'),
    path('workshops/<int:pk>/', v.workshop_detail, name='workshop'),
    path('workshops/<int:pk>/toggle/', v.workshop_toggle, name='toggle'),
    path('workshops/<int:pk>/extend/', v.workshop_extend, name='extend'),
    path('workshops/<int:pk>/export/', v.workshop_export, name='workshop_export'),
    path('workshops/<int:pk>/login-as/', v.login_as, name='login_as'),
    path('return/', v.login_as_return, name='login_as_return'),
    path('payments/', v.payments, name='payments'),
    path('payments/new/', v.payment_new, name='payment_new'),
    path('payments/<int:pk>/', v.receipt, name='receipt'),
    path('payments/<int:pk>/void/', v.payment_void, name='payment_void'),
    path('reports/', v.reports, name='reports'),
    path('ai/', v.ai_usage, name='ai'),
    path('tickets/', v.tickets, name='tickets'),
    path('tickets/<int:pk>/', v.ticket, name='ticket'),
    path('tickets/<int:pk>/status/', v.ticket_status, name='ticket_status'),
    path('quotes/', v.quotes, name='quotes'),
    path('quotes/<int:pk>/handled/', v.quote_handled, name='quote_handled'),
    path('broadcasts/', v.broadcasts, name='broadcasts'),
    path('staff/', v.staff, name='staff'),
    path('staff/new/', v.staff_edit, name='staff_new'),
    path('staff/<int:pk>/', v.staff_edit, name='staff_edit'),
    path('settings/', v.platform_settings, name='settings'),
    path('log/', v.admin_log, name='log'),
    path('backups/', v.backups, name='backups'),
    path('backups/create/', v.backup_create, name='backup_create'),
    path('backups/<str:name>/', v.backup_download, name='backup_download'),
    path('plates/', plates.plates, name='plates'),
    path('plates/new/', plates.plate_edit, name='plate_new'),
    path('plates/preview/', plates.plate_preview, name='plate_preview'),
    path('plates/<int:pk>/', plates.plate_edit, name='plate_edit'),
    path('plates/<int:pk>/toggle/', plates.plate_toggle, name='plate_toggle'),
]
