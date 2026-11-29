from django.urls import path

from . import views

app_name = 'finance'
urlpatterns = [
    path('', views.home, name='home'),
    path('entries/', views.entries, name='entries'),
    path('cashboxes/', views.cashboxes, name='cashboxes'),
    path('cashboxes/<int:pk>/', views.cashbox_statement, name='cashbox'),
    path('customers/<int:pk>/', views.customer_statement, name='customer'),
    path('suppliers/<int:pk>/', views.supplier_statement, name='supplier'),
    path('employees/<int:pk>/', views.employee_statement, name='employee'),
    path('vouchers/add/', views.voucher_add, name='voucher_add'),
    path('vouchers/<int:pk>/cancel/', views.voucher_cancel, name='voucher_cancel'),
]
