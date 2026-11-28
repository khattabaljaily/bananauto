from django.contrib.auth import views as auth_views
from django.urls import path
from . import views

urlpatterns = [
    path('login/', auth_views.LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('team/', views.team, name='team'),
    path('team/new/', views.team_add, name='team_add'),
    path('team/<int:pk>/toggle/', views.team_toggle, name='team_toggle'),
    path('register/', views.register, name='register'),
]
