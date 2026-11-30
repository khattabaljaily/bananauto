from django.urls import path
from . import views

app_name = 'invoices'
urlpatterns = [
    path('', views.invoice_list, name='list'),
    path('from-order/<int:order_pk>/', views.invoice_create, name='create'),
    path('<int:pk>/', views.invoice_detail, name='detail'),
    path('<int:pk>/print/', views.invoice_print, name='print'),
    path('<int:pk>/edit/', views.invoice_edit, name='edit'),
    path('<int:pk>/pay/', views.payment_add, name='pay'),
    path('<int:pk>/refund/', views.refund_add, name='refund'),
    path('<int:pk>/payments/<int:payment_pk>/cancel/', views.payment_cancel, name='payment_cancel'),
]
