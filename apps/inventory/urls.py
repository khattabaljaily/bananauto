from django.urls import path
from . import views

app_name = 'inventory'
urlpatterns = [
    path('', views.part_list, name='list'),
    path('new/', views.part_save, name='create'),
    path('<int:pk>/edit/', views.part_save, name='edit'),
    path('suppliers/', views.supplier_list, name='suppliers'),
    path('suppliers/new/', views.supplier_save, name='supplier_new'),
    path('suppliers/<int:pk>/edit/', views.supplier_save, name='supplier_edit'),
    path('orders/', views.po_list, name='po_list'),
    path('orders/from-low/', views.po_from_low, name='po_from_low'),
    path('orders/<int:pk>/', views.po_detail, name='po_detail'),
    path('orders/<int:pk>/update/', views.po_update, name='po_update'),
    path('<int:pk>/history/', views.part_history, name='history'),
    path('<int:pk>/adjust/', views.part_adjust, name='adjust'),
]
