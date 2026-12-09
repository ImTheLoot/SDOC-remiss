from django import forms

from .models import Field, Section, Template


class TemplateForm(forms.ModelForm):
    class Meta:
        model = Template
        fields = ["name", "is_active"]


class FieldForm(forms.ModelForm):
    choices = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}), required=False,
        help_text="Ett alternativ per rad (bara för 'Val').",
    )

    class Meta:
        model = Field
        fields = ["order", "kind", "label", "help_text", "required", "choices"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["choices"] = "\n".join(self.instance.choices)

    def clean_choices(self):
        return [line.strip() for line in self.cleaned_data["choices"].splitlines() if line.strip()]

    def clean(self):
        data = super().clean()
        if data.get("kind") == Field.Kind.CHOICE and not data.get("choices"):
            self.add_error("choices", "Ett valfält behöver minst ett alternativ.")
        return data


SectionFormSet = forms.inlineformset_factory(
    Template, Section, fields=["order", "heading"], extra=1, can_delete=True,
)
FieldFormSet = forms.inlineformset_factory(
    Section, Field, form=FieldForm, extra=1, can_delete=True,
)
