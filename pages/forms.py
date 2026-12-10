from django import forms

from accounts.models import Organisation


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
