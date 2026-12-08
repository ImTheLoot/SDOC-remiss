from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from audit.mixins import LoggaAdminMixin

from .models import Inkorg, User, Verksamhet


# Djangos färdiga formulär letar efter 'username', så vi gör egna
# som använder personnummer i stället.
class SkapaUserForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("personnummer",)

    def clean_personnummer(self):
        pnr = self.cleaned_data["personnummer"]
        if len(pnr) != 12 or not pnr.isdigit():
            raise forms.ValidationError(
                "Personnumret måste vara 12 siffror (ÅÅÅÅMMDDXXXX)."
            )
        return pnr


class AndraUserForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


@admin.register(User)
class CustomUserAdmin(LoggaAdminMixin, UserAdmin):
    add_form = SkapaUserForm
    form = AndraUserForm
    ordering = ["personnummer"]
    search_fields = ["personnummer", "first_name", "last_name"]
    list_display = [
        "personnummer",
        "first_name",
        "last_name",
        "yrkesroll",
        "verksamhet",
        "ar_verksamhetsadmin",
    ]
    list_filter = ["yrkesroll", "verksamhet", "ar_verksamhetsadmin", "is_active"]
    fieldsets = (
        (None, {"fields": ("personnummer", "password")}),
        ("Personuppgifter", {"fields": ("first_name", "last_name", "email")}),
        ("Arbete", {"fields": ("yrkesroll", "verksamhet", "ar_verksamhetsadmin")}),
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


@admin.register(Verksamhet)
class VerksamhetAdmin(LoggaAdminMixin, admin.ModelAdmin):
    search_fields = ["namn"]


@admin.register(Inkorg)
class InkorgAdmin(LoggaAdminMixin, admin.ModelAdmin):
    list_display = ["namn", "verksamhet", "ar_allman", "omdirigera_till"]
    list_filter = ["verksamhet", "ar_allman"]
    search_fields = ["namn"]
    filter_horizontal = ["medlemmar"]  # två listor sida vid sida för att välja medlemmar
