from django.contrib import admin

from .models import Aktivitet


@admin.register(Aktivitet)
class AktivitetAdmin(admin.ModelAdmin):
    list_display = ["tidpunkt", "anvandare", "handelse", "remiss", "verksamhet"]
    list_filter = ["handelse", "verksamhet"]
    search_fields = ["anvandare__personnummer", "beskrivning"]
    date_hierarchy = "tidpunkt"  # klickbar datumnavigering överst i listan

    # Loggen ska gå att läsa men aldrig ändras, inte ens av superuser.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False