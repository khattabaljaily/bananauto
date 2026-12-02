from django.conf import settings
from django.contrib import admin
from django.urls import path, include

from apps.billing import views as billing_views
from apps.core import views as core_views, public_views
from apps.customers import views as customers_views
from apps.roadside import valet as valet_views, views as roadside_views
from apps.workorders import views as order_views, views_extra, views_files

urlpatterns = [
    path('i/<str:token>/', billing_views.verify, name='verify_invoice'),
    path('v/<str:token>/', customers_views.passport, name='passport'),
    path('t/<str:token>/', order_views.track, name='track'),
    path('v/<str:token>/sos/', roadside_views.sos, name='sos'),
    path('v/<str:token>/sos/<str:req_token>/', roadside_views.sos_status, name='sos_status'),
    path('v/<str:token>/valet/', valet_views.valet, name='valet'),
    path('v/<str:token>/valet/<str:req_token>/', valet_views.valet_status, name='valet_status'),
    path('c/<str:token>/', views_extra.claim_public, name='claim_public'),
    path('sig/<int:pk>/', views_files.signature_image, name='signature_image'),
    path('w/<slug:slug>/', public_views.workshop_page, name='workshop_page'),
    path(settings.ADMIN_URL, admin.site.urls),   # a private address in production (secrets.json)
    path('i18n/', include('django.conf.urls.i18n')),
    path('', include('apps.accounts.urls')),
    path('', include('apps.core.urls')),
    path('customers/', include('apps.customers.urls')),
    path('orders/', include('apps.workorders.urls')),
    path('roadside/', include('apps.roadside.urls')),
    path('platform/', include('apps.console.urls')),
    path('', include('apps.console.tenant_urls')),
    path('settings/', core_views.workshop_settings, name='workshop_settings'),
    path('settings/public-page/', public_views.public_settings, name='public_settings'),
    path('settings/public-page/services/add/', public_views.public_service_add, name='public_service_add'),
    path('settings/public-page/services/<int:pk>/delete/', public_views.public_service_delete, name='public_service_delete'),
    path('inventory/', include('apps.inventory.urls')),
    path('reports/', include('apps.reports.urls')),
    path('invoices/', include('apps.billing.urls')),
    path('finance/', include('apps.finance.urls')),
    path('staff/', include('apps.payroll.urls')),
]

from django.conf.urls.static import static

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
