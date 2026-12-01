from django.urls import path
from . import views

app_name = 'customers'
urlpatterns = [
    path('', views.customer_list, name='list'),
    path('suggest/', views.customer_suggest, name='suggest'),
    path('reminders/', views.reminders, name='reminders'),
    path('packages/', views.packages, name='packages'),
    path('packages/sell/', views.package_sell, name='package_sell'),
    path('packages/<int:pk>/toggle/', views.package_toggle, name='package_toggle'),
    path('packages/<int:pk>/cancel/', views.package_cancel, name='package_cancel'),
    path('bookings/', views.bookings, name='bookings'),
    path('bookings/<int:pk>/done/', views.booking_done, name='booking_done'),
    path('reminders/<int:pk>/send/', views.reminder_send, name='reminder_send'),
    path('vehicles/<int:pk>/', views.vehicle_detail, name='vehicle_detail'),
    path('vehicles/<int:pk>/edit/', views.vehicle_edit, name='vehicle_edit'),
    path('<int:pk>/edit/', views.customer_edit, name='customer_edit'),
    path('<int:pk>/delete/', views.customer_delete, name='customer_delete'),
    path('vehicles/<int:pk>/delete/', views.vehicle_delete, name='vehicle_delete'),
    path('vehicles/<int:pk>/sticker/', views.sticker, name='sticker'),
    path('new/', views.customer_create, name='create'),
    path('<int:pk>/', views.customer_detail, name='detail'),
    path('<int:customer_pk>/vehicles/new/', views.vehicle_create, name='vehicle_create'),
]
