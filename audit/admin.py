from django.contrib import admin

from .models import Aktivitet
from .queries import far_se_logg, synlig_logg


@admin.register(Aktivitet)
class AktivitetAdmin(admin.ModelAdmin):
    list_display = [
        "tidpunkt", "anvandare", "handelse", "entitetstyp", "remiss", "grupp", "organisation",
    ]
    list_filter = ["handelse", "entitetstyp", "organisation"]
    search_fields = ["anvandare__personnummer", "anvandare__last_name", "beskrivning"]
    date_hierarchy = "tidpunkt"  # klickbar datumnavigering överst i listan

    # Loggen ska gå att läsa men aldrig ändras, inte ens av superuser.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    # Vem som får se loggen, och vilka rader.
    def has_module_permission(self, request):
        return far_se_logg(request.user)

    def has_view_permission(self, request, obj=None):
        return far_se_logg(request.user)

    def get_queryset(self, request):
        return synlig_logg(request.user)

    def get_list_filter(self, request):
        # Organisationsadmin ska inte se en lista över alla organisationer
        if request.user.is_superuser:
            return self.list_filter
        return ["handelse", "entitetstyp"]
