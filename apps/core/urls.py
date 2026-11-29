from django.urls import path
from . import ops_views as ops, views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('search/', views.search, name='search'),
    path('messages/', ops.notifications, name='notifications'),
    path('messages/<int:pk>/send/', ops.notification_send, name='notification_send'),
    path('messages/<int:pk>/skip/', ops.notification_skip, name='notification_skip'),
    path('expenses/', ops.expenses, name='expenses'),
    path('expenses/<int:pk>/delete/', ops.expense_delete, name='expense_delete'),
    path('activity/', ops.activity, name='activity'),
    path('settings/export/', ops.export_data, name='export_data'),
    path('manifest.webmanifest', ops.manifest, name='manifest'),
    path('sw.js', ops.service_worker, name='sw'),
    path('offline/', ops.offline, name='offline'),
]
