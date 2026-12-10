"""Formulär, svar och visning för referrals.Remissmall.

Mallens frågor ligger i Remissmall.falt, en lista med t.ex.
    {"namn": "rokare", "etikett": "Rökare?", "typ": "val", "alternativ": ["Ja", "Nej"],
     "obligatorisk": True, "hjalptext": "..."}
typ: text, lang_text, val, kryssruta, datum, bild. Svaren sparas i Remiss.mall_data,
nycklade på 'namn'. Bilder sparas som bilagor och svaret är bilagans id.
"""

import datetime

from django import forms
from django.core.validators import FileExtensionValidator

from files.services import IMAGE_EXTENSIONS, attach, validate_size

# Samma regler som files.store, så formuläret felar innan något sparas.
IMAGE_VALIDATORS = [FileExtensionValidator(IMAGE_EXTENSIONS), validate_size]


def falt(mall):
    """Mallens giltiga fält (dicts med namn). Tom lista om mallen saknas."""
    if mall is None:
        return []
    return [f for f in mall.falt if isinstance(f, dict) and f.get("namn")]


def _form_field(f):
    common = {
        "label": f.get("etikett") or f["namn"],
        "help_text": f.get("hjalptext", ""),
        "required": bool(f.get("obligatorisk")),
    }
    typ = f.get("typ")
    if typ == "lang_text":
        return forms.CharField(widget=forms.Textarea, **common)
    if typ == "val":
        return forms.ChoiceField(choices=[("", "–")] + [(c, c) for c in f.get("alternativ", [])], **common)
    if typ == "kryssruta":
        return forms.BooleanField(**common)
    if typ == "datum":
        return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **common)
    if typ == "bild":
        return forms.ImageField(validators=IMAGE_VALIDATORS, **common)
    return forms.CharField(**common)  # "text" och okänd typ


def build_form(mall) -> type[forms.Form]:
    """Bygg en Django-Form-klass från en Remissmall. Fältnamn = mallfältets 'namn'."""
    return type("MallForm", (forms.Form,), {f["namn"]: _form_field(f) for f in falt(mall)})


def save_answers(form, *, remiss, user) -> dict:
    """Validerat formulär -> mall_data. Bilder sparas som bilagor på remissen."""
    answers = {}
    for name, value in form.cleaned_data.items():
        if value is None:  # tomt valfritt datum/bild
            continue
        if hasattr(value, "chunks"):  # uppladdad bild
            value = attach(value, remiss=remiss, attached_by=user, kind="image").pk
        elif isinstance(value, datetime.date):
            value = value.isoformat()
        answers[name] = value
    return answers
