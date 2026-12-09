from django.urls import path

from . import views

app_name = "remisstemplates"

urlpatterns = [
    path("", views.template_list, name="list"),
    path("new/", views.template_new, name="new"),
    path("<int:pk>/", views.template_edit, name="edit"),
    path("<int:pk>/sections/<int:sid>/", views.section_edit, name="section"),
]
