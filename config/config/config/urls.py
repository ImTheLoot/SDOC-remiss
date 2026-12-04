from django.contrib import admin
from django.urls import include, path

# OBS: /media/ routas medvetet INTE - filer nås bara via files:download (behörighetskontroll + logg).
urlpatterns = [
    path("admin/", admin.site.urls),
    path("files/", include("files.urls")),
    path("log/", include("activitylog.urls")),
    path("templates/", include("remisstemplates.urls")),
]
