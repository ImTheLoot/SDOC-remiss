from django import forms
from django.core.exceptions import ValidationError

from accounts.models import Grupp, Organisation, User
from accounts.personnummer import normalisera


class PatientremissForm(forms.Form):
    """Formuläret när en patient skickar en remiss om sig själv."""

    # Bara organisationer som har en aktiv allmän grupp tar emot patientremisser
    organisation = forms.ModelChoiceField(
        queryset=Organisation.objects.filter(
            grupper__ar_allman=True, grupper__ar_aktiv=True
        ).distinct(),
        label="Mottagare",
        empty_label="Välj mottagning",
    )
    anledning = forms.CharField(
        label="Anledning till remiss",
        widget=forms.Textarea(attrs={"rows": 3}),
        required=False,
    )
    symtombeskrivning = forms.CharField(
        label="Beskriv dina symtom",
        widget=forms.Textarea(attrs={"rows": 6}),
    )


class SkapaAnvandareForm(forms.ModelForm):
    """Admin skapar ett nytt personalkonto. Patientkonton skapas inte här."""

    personnummer = forms.CharField(
        label="Personnummer",
        help_text="ÅÅÅÅMMDD-XXXX",
    )
    losenord = forms.CharField(
        label="Lösenord",
        widget=forms.PasswordInput(),
        min_length=8,
    )
    grupper = forms.ModelMultipleChoiceField(
        queryset=Grupp.objects.none(),
        label="Grupper",
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = User
        fields = [
            "personnummer",
            "first_name",
            "last_name",
            "email",
            "yrkesroll",
            "ar_organisationsadmin",
        ]
        labels = {
            "first_name": "Förnamn",
            "last_name": "Efternamn",
            "email": "E-post",
            "yrkesroll": "Yrkesroll",
            "ar_organisationsadmin": "Organisationsadmin",
        }

    def __init__(self, *args, organisation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organisation = organisation
        # Yrkesroll ska alltid väljas för personal (styr åtkomst till personalsidor)
        self.fields["yrkesroll"].required = True
        self.fields["yrkesroll"].choices = User.Yrkesroll.choices
        # Bara grupper i adminens egen organisation går att välja
        if organisation is not None:
            self.fields["grupper"].queryset = Grupp.objects.filter(
                organisation=organisation
            )

    def clean_personnummer(self):
        pnr = normalisera(self.cleaned_data["personnummer"])  # kastar fel vid fel format
        if User.objects.filter(personnummer=pnr).exists():
            raise ValidationError("Det finns redan en användare med det personnumret.")
        return pnr

    def save(self, commit=True):
        # create_user hashar lösenordet och normaliserar personnumret
        user = User.objects.create_user(
            self.cleaned_data["personnummer"],
            self.cleaned_data["losenord"],
            first_name=self.cleaned_data["first_name"],
            last_name=self.cleaned_data["last_name"],
            email=self.cleaned_data["email"],
            yrkesroll=self.cleaned_data["yrkesroll"],
            ar_organisationsadmin=self.cleaned_data["ar_organisationsadmin"],
            organisation=self.organisation,
        )
        self.instance = user
        if commit:
            user.grupper.set(self.cleaned_data["grupper"])
        return user


class RedigeraAnvandareForm(forms.ModelForm):
    """Admin redigerar ett befintligt personalkonto. Personnummer ändras inte här."""

    grupper = forms.ModelMultipleChoiceField(
        queryset=Grupp.objects.none(),
        label="Grupper",
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "email",
            "yrkesroll",
            "ar_organisationsadmin",
        ]
        labels = {
            "first_name": "Förnamn",
            "last_name": "Efternamn",
            "email": "E-post",
            "yrkesroll": "Yrkesroll",
            "ar_organisationsadmin": "Organisationsadmin",
        }

    def __init__(self, *args, organisation=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Blank tillåts: admin- och IT-konton behöver inte ha en yrkesroll
        self.fields["yrkesroll"].choices = [("", "Ingen (ej personal)")] + list(
            User.Yrkesroll.choices
        )
        if organisation is not None:
            self.fields["grupper"].queryset = Grupp.objects.filter(
                organisation=organisation
            )
        if self.instance and self.instance.pk:
            self.fields["grupper"].initial = self.instance.grupper.all()

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            user.grupper.set(self.cleaned_data["grupper"])
        return user


class GruppForm(forms.ModelForm):
    """Admin skapar en ny grupp (remisskorg) i sin egen organisation."""

    class Meta:
        model = Grupp
        fields = ["namn", "beskrivning", "medlemmar", "ar_allman", "ar_aktiv"]
        labels = {
            "namn": "Namn",
            "beskrivning": "Beskrivning",
            "medlemmar": "Medlemmar",
            "ar_allman": "Allmän grupp (tar emot patienternas egna remisser)",
            "ar_aktiv": "Aktiv (går att skicka remisser till)",
        }
        widgets = {
            "beskrivning": forms.Textarea(attrs={"rows": 3}),
            "medlemmar": forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, organisation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organisation = organisation
        self.fields["ar_aktiv"].initial = True
        # Bara personal i den egna organisationen kan vara medlemmar
        if organisation is not None:
            self.fields["medlemmar"].queryset = User.objects.filter(
                organisation=organisation, patient__isnull=True
            ).order_by("first_name", "last_name")

    def save(self, commit=True):
        grupp = super().save(commit=False)
        if self.organisation is not None:
            grupp.organisation = self.organisation
        if commit:
            grupp.save()
            self.save_m2m()
        return grupp
