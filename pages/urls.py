from django.urls import path
from . import views

urlpatterns = [
    path('', views.overview, name='overview'),
    path('create_referral/', views.create_referral, name='create_referral'),
    path('my_referrals/', views.my_referrals, name='my_referrals'),
    path('inbox/', views.inbox, name='inbox'),
    path('waiting_list/', views.waiting_list, name='waiting_list'),
    path('users/', views.users, name='users'),
    path('groups/', views.groups, name='groups'),
    path('groups/<int:group_id>/edit/', views.edit_group, name='edit_group'),
    path('groups/<int:group_id>/delete/', views.delete_group, name='delete_group'),
    path('referral_templates/', views.referral_templates, name='referral_templates'),
    path('referral_templates/<int:mall_id>/delete/', views.delete_template, name='delete_template'),
    path('activity/', views.activity, name='activity'),
    path('redirect/', views.redirect_user, name='redirect_user'),
    path('register/', views.register, name='register'),
    path('patient/ny_remiss/', views.patient_create_referral, name='patient_create_referral'),
    path('patient/remisser/', views.patient_referrals, name='patient_referrals'),
    path('patient/remisser/<int:remiss_id>/', views.patient_referral_detail, name='patient_referral_detail'),
    path("users/create/", views.create_user, name="create_user"),
    path("users/<int:user_id>/edit/", views.edit_user, name="edit_user"),
    path("users/<int:user_id>/toggle/", views.toggle_user_active, name="toggle_user_active"),
    path('referrals/<int:remiss_id>/', views.referral_detail, name='referral_detail'),
    path('referrals/<int:remiss_id>/pdf/', views.referral_pdf, name='referral_pdf'),
    path('referrals/<int:remiss_id>/send/', views.send_draft, name='send_draft'),
    path('referrals/<int:remiss_id>/action/', views.referral_action, name='referral_action'),
]