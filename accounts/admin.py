from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from audit.mixins import LoggaAdminMixin

from .models import Grupp, Organisation, User
from .personnummer import normalisera


# Djangos färdiga formulär letar efter 'username', så vi gör egna
# som använder personnummer i stället.
class SkapaUserForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("personnummer",)

    def clean_personnummer(self):
        # Med eller utan bindestreck, sparas som ÅÅÅÅMMDD-XXXX
        pnr = normalisera(self.cleaned_data["personnummer"])
        if User.objects.filter(personnummer=pnr).exists():
            raise forms.ValidationError("Det finns redan en användare med det personnumret.")
        return pnr


class AndraUserForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"

    def clean_personnummer(self):
        return normalisera(self.cleaned_data["personnummer"])


@admin.register(User)
class CustomUserAdmin(LoggaAdminMixin, UserAdmin):
    add_form = SkapaUserForm
    form = AndraUserForm
    ordering = ["personnummer"]
    search_fields = ["personnummer", "first_name", "last_name", "email"]
    list_display = [
        "personnummer",
        "first_name",
        "last_name",
        "yrkesroll",
        "organisation",
        "ar_organisationsadmin",
    ]
    list_filter = ["yrkesroll", "organisation", "ar_organisationsadmin", "is_active"]
    fieldsets = (
        (None, {"fields": ("personnummer", "password")}),
        ("Personuppgifter", {"fields": ("first_name", "last_name", "email")}),
        ("Arbete", {"fields": ("yrkesroll", "organisation", "ar_organisationsadmin")}),
        ("Behörigheter", {"fields": ("is_active", "is_staff", "is_superuser")}),
    )
    # Formuläret när man skapar en ny användare
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("personnummer", "password1", "password2"),
            },
        ),
    )

    # Användare raderas aldrig, då försvinner spåren av vad de gjort.
    # Avaktivera dem i stället genom att bocka ur "Aktiv" (is_active).
    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Organisation)
class OrganisationAdmin(LoggaAdminMixin, admin.ModelAdmin):
    search_fields = ["namn"]


@admin.register(Grupp)
class GruppAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["namn", "organisation", "ar_aktiv", "ar_allman", "omdirigera_till"]
    list_filter = ["organisation", "ar_aktiv", "ar_allman"]
    search_fields = ["namn"]
    filter_horizontal = ["medlemmar"]  # två listor sida vid sida för att välja medlemmar

    # Grupper raderas inte, de inaktiveras (bocka ur "Aktiv")
    def has_delete_permission(self, request, obj=None):
        return False
