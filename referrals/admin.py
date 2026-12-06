from django.contrib import admin

from .models import Omnamnande, Oppning, Patient, Remiss, Svar, Tagg, Vidarebefordran


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ["personnummer", "fornamn", "efternamn", "fodelsedatum"]
    search_fields = ["personnummer", "fornamn", "efternamn"]


@admin.register(Tagg)
class TaggAdmin(admin.ModelAdmin):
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
class RemissAdmin(admin.ModelAdmin):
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
admin.site.register(Svar)
admin.site.register(Vidarebefordran)
admin.site.register(Omnamnande)
