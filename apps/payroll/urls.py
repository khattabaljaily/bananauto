from django.urls import path

from . import views

app_name = 'payroll'
urlpatterns = [
    path('', views.home, name='home'),
    path('employees/new/', views.employee_save, name='employee_new'),
    path('employees/<int:pk>/edit/', views.employee_save, name='employee_edit'),
    path('employees/<int:pk>/delete/', views.employee_delete, name='employee_delete'),
    path('advances/', views.advances, name='advances'),
    path('advances/<int:pk>/cancel/', views.advance_cancel, name='advance_cancel'),
    path('incentives/', views.incentives, name='incentives'),
    path('incentives/<int:pk>/cancel/', views.incentive_cancel, name='incentive_cancel'),
    path('payslips/', views.payslips, name='payslips'),
    path('payslips/new/', views.payslip_new, name='payslip_new'),
    path('payslips/<int:pk>/', views.payslip_detail, name='payslip'),
    path('payslips/<int:pk>/pay/', views.payslip_pay, name='payslip_pay'),
    path('payslips/<int:pk>/cancel/', views.payslip_cancel, name='payslip_cancel'),
    path('payslips/<int:pk>/delete/', views.payslip_delete, name='payslip_delete'),
    path('report/', views.report, name='report'),
    path('technicians/', views.technicians, name='technicians'),
    path('technicians/new/', views.technician_save, name='technician_new'),
    path('technicians/<int:pk>/edit/', views.technician_save, name='technician_edit'),
    path('accounts/<int:pk>/toggle/', views.account_toggle, name='account_toggle'),
    path('accounts/<int:pk>/delete/', views.account_delete, name='account_delete'),
]
