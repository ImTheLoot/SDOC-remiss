from django.contrib import admin
from audit.mixins import LoggaAdminMixin

from .models import Omnamnande, Oppning, Patient, Remiss, Svar, Tagg, Vidarebefordran


@admin.register(Patient)
class PatientAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["personnummer", "fornamn", "efternamn", "fodelsedatum"]
    search_fields = ["personnummer", "fornamn", "efternamn"]


@admin.register(Tagg)
class TaggAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["namn", "verksamhet", "farg"]
    list_filter = ["verksamhet"]


# "Inlines" visar svar, vidarebefordringar och omnämnanden direkt
# inne på remissens sida, i stället för på separata sidor.
class SvarInline(admin.StackedInline):
    model = Svar
    extra = 0  # visa inga tomma extra-formulär


class VidarebefordranInline(admin.TabularInline):
    model = Vidarebefordran
    fk_name = "remiss"
    extra = 0


class OmnamnandeInline(admin.TabularInline):
    model = Omnamnande
    extra = 0

class OppningInline(admin.TabularInline):
    model = Oppning
    extra = 0
    readonly_fields = ["anvandare", "forst_oppnad", "senast_oppnad"]
    can_delete = False


@admin.register(Remiss)
class RemissAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = [
        "id",
        "patient",
        "avsandare",
        "mottagare_inkorg",
        "mottagare_person",
        "prioritet",
        "status",
        "skapad",
    ]
    list_filter = ["prioritet", "status", "fran_patient", "mottagare_inkorg"]
    search_fields = ["patient__personnummer", "patient__efternamn", "text"]
    filter_horizontal = ["taggar"]
    inlines = [SvarInline, VidarebefordranInline, OmnamnandeInline, OppningInline]


# Egna sidor också, så man kan söka bland alla svar/omnämnanden
class LoggadAdmin(LoggaAdminMixin, admin.ModelAdmin):
    """Vanlig admin-sida som loggar ändringar, för modeller utan egen admin-klass."""

admin.site.register(Svar, LoggadAdmin)
admin.site.register(Vidarebefordran, LoggadAdmin)
admin.site.register(Omnamnande, LoggadAdmin)
