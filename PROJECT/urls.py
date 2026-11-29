from django.contrib import admin
from django.urls import path, include

from apps.billing import views as billing_views
from apps.core import views as core_views
from apps.customers import views as customers_views
from apps.roadside import views as roadside_views
from apps.workorders import views as order_views

urlpatterns = [
    path('i/<str:token>/', billing_views.verify, name='verify_invoice'),
    path('v/<str:token>/', customers_views.passport, name='passport'),
    path('t/<str:token>/', order_views.track, name='track'),
    path('v/<str:token>/sos/', roadside_views.sos, name='sos'),
    path('v/<str:token>/sos/<str:req_token>/', roadside_views.sos_status, name='sos_status'),
    path('admin/', admin.site.urls),
    path('i18n/', include('django.conf.urls.i18n')),
    path('', include('apps.accounts.urls')),
    path('', include('apps.core.urls')),
    path('customers/', include('apps.customers.urls')),
    path('orders/', include('apps.workorders.urls')),
    path('roadside/', include('apps.roadside.urls')),
    path('platform/', include('apps.console.urls')),
    path('', include('apps.console.tenant_urls')),
    path('settings/', core_views.workshop_settings, name='workshop_settings'),
    path('inventory/', include('apps.inventory.urls')),
    path('reports/', include('apps.reports.urls')),
    path('invoices/', include('apps.billing.urls')),
    path('finance/', include('apps.finance.urls')),
    path('staff/', include('apps.payroll.urls')),
]

from django.conf import settings
from django.conf.urls.static import static

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
