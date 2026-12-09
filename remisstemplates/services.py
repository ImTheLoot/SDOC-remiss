import datetime

from django import forms
from django.core.validators import FileExtensionValidator

from files.services import IMAGE_EXTENSIONS, attach, validate_size

from .models import Template


def _iter_fields(snap):
    for section in snap.get("sections", []):
        yield from section.get("fields", [])


# Samma regler som files.store (delas därifrån), så formuläret felar innan något sparas.
IMAGE_VALIDATORS = [FileExtensionValidator(IMAGE_EXTENSIONS), validate_size]


def _form_field(f):
    common = {"label": f["label"], "help_text": f.get("help_text", ""), "required": f.get("required", False)}
    kind = f["kind"]
    if kind == "textarea":
        return forms.CharField(widget=forms.Textarea, **common)
    if kind == "choice":
        return forms.ChoiceField(choices=[("", "–")] + [(c, c) for c in f.get("choices", [])], **common)
    if kind == "checkbox":
        return forms.BooleanField(**common)
    if kind == "date":
        return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **common)
    if kind == "image":
        return forms.ImageField(validators=IMAGE_VALIDATORS, **common)
    return forms.CharField(**common)  # "text" och okänd typ


def build_form(snap: dict) -> type[forms.Form]:
    """Bygg en Django-Form-klass från en mall-snapshot. Fältnamn: f_<field_id>."""
    fields = {f"f_{f['id']}": _form_field(f) for f in _iter_fields(snap)}
    return type("RemissForm", (forms.Form,), fields)


def save_answers(form, *, remiss, user) -> dict:
    """Validerat formulär -> JSON-svar nycklade på str(field_id). Bilder sparas som Attachments."""
    answers = {}
    for name, value in form.cleaned_data.items():
        field_id = name.removeprefix("f_")
        if value is None:  # tomt valfritt datum/bild
            continue
        if hasattr(value, "chunks"):  # uppladdad bild
            value = attach(value, remiss=remiss, attached_by=user, kind="image").pk
        elif isinstance(value, datetime.date):
            value = value.isoformat()
        answers[field_id] = value
    return answers


def snapshot(template: Template) -> dict:
    """Hela mallen som JSON. Sparas på remissen så senare malländringar inte påverkar den.

    Konvention: remiss.mall_data = {"mall": snapshot(mall), "svar": save_answers(...)}
    """
    return {
        "template_id": template.pk,
        "name": template.name,
        "sections": [
            {
                "heading": section.heading,
                "fields": [
                    {
                        "id": f.pk,
                        "kind": f.kind,
                        "label": f.label,
                        "help_text": f.help_text,
                        "required": f.required,
                        "choices": list(f.choices),
                    }
                    for f in section.fields.all()
                ],
            }
            for section in template.sections.prefetch_related("fields")
        ],
    }
