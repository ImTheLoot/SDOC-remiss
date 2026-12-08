from django.urls import path
from . import views

urlpatterns = [
    path('', views.overview, name='overview'),
    path('create_referral/', views.create_referral, name='create_referral'),
    path('my_referrals/', views.my_referrals, name='my_referrals'),
    path('inbox/', views.inbox, name='inbox'),
    path('waiting_list/', views.waiting_list, name='waiting_list'),
]