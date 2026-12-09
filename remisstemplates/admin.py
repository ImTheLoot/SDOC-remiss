from django.contrib import admin

from .models import Field, Section, Template

admin.site.register([Template, Section, Field])
