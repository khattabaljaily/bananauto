from django.urls import path
from . import views

app_name = 'orders'
urlpatterns = [
    path('bays/', views.bays_board, name='bays'),
    path('bays/new/', views.bay_create, name='bay_create'),
    path('bays/assign/', views.bay_assign, name='bay_assign'),
    path('bays/<int:pk>/delete/', views.bay_delete, name='bay_delete'),
    path('<int:pk>/estimate/', views.order_estimate, name='estimate'),
    path('quick/', views.quick_reception, name='quick'),
    path('quick/plate/', views.quick_plate, name='quick_plate'),
    path('quick/lookup/', views.quick_lookup, name='quick_lookup'),
    path('obd/', views.obd_lookup, name='obd'),
    path('', views.order_list, name='list'),
    path('new/', views.order_create, name='create'),
    path('<int:pk>/', views.order_detail, name='detail'),
    path('<int:pk>/items/add/', views.item_add, name='item_add'),
    path('<int:pk>/items/<int:item_pk>/delete/', views.item_delete, name='item_delete'),
    path('<int:pk>/extras/add/', views.extra_add, name='extra_add'),
    path('<int:pk>/packages/<int:purchase_pk>/use/', views.use_package, name='use_package'),
    path('<int:pk>/photos/<int:photo_pk>/toggle/', views.photo_toggle, name='photo_toggle'),
    path('<int:pk>/diagnose/', views.diagnose, name='diagnose'),
    path('<int:pk>/diagnosis/<int:diag_pk>/apply/', views.apply_suggestions, name='apply_suggestions'),
    path('<int:pk>/zones/', views.save_zones, name='save_zones'),
    path('<int:pk>/explain/', views.explain, name='explain'),
    path('<int:pk>/photos/add/', views.photo_add, name='photo_add'),
    path('<int:pk>/photos/<int:photo_pk>/analyze/', views.photo_analyze, name='photo_analyze'),
    path('<int:pk>/status/', views.set_status, name='set_status'),
]
