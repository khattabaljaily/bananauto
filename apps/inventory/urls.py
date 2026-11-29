from django.urls import path
from . import views

app_name = 'inventory'
urlpatterns = [
    path('', views.part_list, name='list'),
    path('new/', views.part_save, name='create'),
    path('<int:pk>/edit/', views.part_save, name='edit'),
    path('<int:pk>/history/', views.part_history, name='history'),
    path('<int:pk>/adjust/', views.part_adjust, name='adjust'),
]
