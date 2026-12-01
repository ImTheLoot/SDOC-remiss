from django.contrib import admin

from .models import Aktivitet


@admin.register(Aktivitet)
class AktivitetAdmin(admin.ModelAdmin):
    list_display = ["tidpunkt", "anvandare", "handelse", "remiss", "verksamhet"]
    list_filter = ["handelse", "verksamhet"]
    search_fields = ["anvandare__personnummer", "beskrivning"]
    date_hierarchy = "tidpunkt"  # klickbar datumnavigering överst i listan
