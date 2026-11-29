from django.urls import path
from . import views

app_name = 'roadside'
urlpatterns = [
    path('', views.roadside_list, name='list'),
    path('<int:pk>/', views.roadside_detail, name='detail'),
    path('<int:pk>/update/', views.roadside_update, name='update'),
    path('<int:pk>/order/', views.roadside_to_order, name='to_order'),
]
