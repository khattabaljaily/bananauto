from django.urls import path

from . import tenant_views as v

urlpatterns = [
    path('subscription/', v.subscription, name='subscription'),
    path('subscription/receipts/<int:pk>/', v.my_receipt, name='my_receipt'),
    path('support/', v.support, name='support'),
    path('support/new/', v.support_new, name='support_new'),
    path('support/<int:pk>/', v.support_ticket, name='support_ticket'),
    path('support/<int:pk>/close/', v.support_close, name='support_close'),
    path('news/', v.news, name='news'),
    path('quote/', v.quote, name='quote'),
]
