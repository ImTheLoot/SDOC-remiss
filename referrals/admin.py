from django.contrib import admin
from audit.mixins import LoggaAdminMixin

from .models import (
    Omnamnande,
    Oppning,
    Patient,
    Remiss,
    Remissmall,
    Svar,
    Tagg,
    Vidarebefordran,
)


@admin.register(Patient)
class PatientAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["personnummer", "fornamn", "efternamn", "fodelsedatum", "telefon", "epost"]
    readonly_fields = ["fodelsedatum"]  # räknas ut från personnumret
    search_fields = ["personnummer", "fornamn", "efternamn"]


@admin.register(Tagg)
class TaggAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["namn", "organisation", "farg"]
    list_filter = ["organisation"]


@admin.register(Remissmall)
class RemissmallAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["namn", "organisation", "remisstyp", "ar_aktiv", "uppdaterad"]
    list_filter = ["organisation", "remisstyp", "ar_aktiv"]
    search_fields = ["namn"]


# Remisser och deras historik raderas aldrig: det ska alltid gå att se
# vem som gjorde vad. En felaktig remiss avvisas i stället.
class IngenRaderingMixin:
    def has_delete_permission(self, request, obj=None):
        return False


# "Inlines" visar svar, vidarebefordringar och omnämnanden direkt
# inne på remissens sida, i stället för på separata sidor.
class SvarInline(admin.StackedInline):
    model = Svar
    extra = 0  # visa inga tomma extra-formulär
    can_delete = False


class VidarebefordranInline(admin.TabularInline):
    model = Vidarebefordran
    fk_name = "remiss"
    extra = 0
    can_delete = False


class OmnamnandeInline(admin.TabularInline):
    model = Omnamnande
    extra = 0
    can_delete = False

class OppningInline(admin.TabularInline):
    model = Oppning
    extra = 0
    readonly_fields = ["anvandare", "forst_oppnad", "senast_oppnad"]
    can_delete = False


@admin.register(Remiss)
class RemissAdmin(LoggaAdminMixin, IngenRaderingMixin, admin.ModelAdmin):
    list_display = [
        "remissnummer",
        "patient",
        "avsandare",
        "mottagare_grupp",
        "handlaggare",
        "prioritet",
        "status",
        "skickad",
    ]
    list_filter = ["status", "prioritet", "remisstyp", "fran_patient", "mottagare_grupp"]
    search_fields = ["patient__personnummer", "patient__efternamn", "anledning"]
    filter_horizontal = ["taggar"]
    inlines = [SvarInline, VidarebefordranInline, OmnamnandeInline, OppningInline]


# Egna sidor också, så man kan söka bland alla svar/omnämnanden
class LoggadAdmin(LoggaAdminMixin, admin.ModelAdmin):
    """Vanlig admin-sida som loggar ändringar, för modeller utan egen admin-klass."""

class HistorikAdmin(IngenRaderingMixin, LoggadAdmin):
    """Som LoggadAdmin, men utan radering."""


admin.site.register(Svar, HistorikAdmin)
admin.site.register(Vidarebefordran, HistorikAdmin)
admin.site.register(Omnamnande, HistorikAdmin)
