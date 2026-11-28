from django.urls import path
from . import views

app_name = 'customers'
urlpatterns = [
    path('', views.customer_list, name='list'),
    path('reminders/', views.reminders, name='reminders'),
    path('bookings/', views.bookings, name='bookings'),
    path('bookings/<int:pk>/done/', views.booking_done, name='booking_done'),
    path('vehicles/<int:pk>/sticker/', views.sticker, name='sticker'),
    path('new/', views.customer_create, name='create'),
    path('<int:pk>/', views.customer_detail, name='detail'),
    path('<int:customer_pk>/vehicles/new/', views.vehicle_create, name='vehicle_create'),
]
