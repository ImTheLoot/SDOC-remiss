from django.urls import path
from . import views

urlpatterns = [
    path('', views.overview, name='overview'),
    path('create_referral/', views.create_referral, name='create_referral'),
    path('my_referrals/', views.my_referrals, name='my_referrals'),
    path('inbox/', views.inbox, name='inbox'),
    path('waiting_list/', views.waiting_list, name='waiting_list'),
    path('users/', views.users, name='users'),
    path('groups', views.groups, name='groups'),
    path('referral_templates/', views.referral_templates, name='referral_templates'),
    path('activity/', views.activity, name='activity'),
    path('redirect/', views.redirect_user, name='redirect_user'),
]