from django.contrib.auth import views as auth_views
from django.urls import path
from . import views
from .forms import NewPasswordForm, ResetRequestForm, SignInForm

urlpatterns = [
    path('login/', auth_views.LoginView.as_view(template_name='login.html', authentication_form=SignInForm,
                                                       redirect_authenticated_user=True), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('register/', views.register, name='register'),
    path('users/permissions/', views.permissions, name='permissions'),
    path('password/reset/', auth_views.PasswordResetView.as_view(
        template_name='auth/reset.html', form_class=ResetRequestForm,
        email_template_name='auth/reset_email.txt', subject_template_name='auth/reset_subject.txt'), name='password_reset'),
    path('password/reset/sent/', auth_views.PasswordResetDoneView.as_view(template_name='auth/reset_done.html'),
         name='password_reset_done'),
    path('password/reset/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(template_name='auth/reset_confirm.html', form_class=NewPasswordForm),
         name='password_reset_confirm'),
    path('password/reset/complete/', auth_views.PasswordResetCompleteView.as_view(template_name='auth/reset_complete.html'),
         name='password_reset_complete'),
]
