from django.urls import path
from . import valet, views

app_name = 'roadside'
urlpatterns = [
    path('valet/', valet.valet_list, name='valet_list'),
    path('valet/<int:pk>/', valet.valet_detail, name='valet_detail'),
    path('valet/<int:pk>/update/', valet.valet_update, name='valet_update'),
    path('valet/<int:pk>/order/', valet.valet_to_order, name='valet_to_order'),
    path('', views.roadside_list, name='list'),
    path('<int:pk>/', views.roadside_detail, name='detail'),
    path('<int:pk>/update/', views.roadside_update, name='update'),
    path('<int:pk>/order/', views.roadside_to_order, name='to_order'),
]
