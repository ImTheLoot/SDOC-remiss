from django.urls import path

from . import views

app_name = "files"

urlpatterns = [
    path("upload/<int:ct_id>/<int:obj_id>/", views.upload, name="upload"),
    path("<int:att_id>/", views.download, name="download"),
    path("<int:att_id>/remove/", views.remove, name="remove"),
]
