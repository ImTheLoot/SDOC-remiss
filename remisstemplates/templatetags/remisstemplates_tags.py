import base64

from django import template
from django.urls import reverse

from files.services import attachments_for

register = template.Library()

MISSING = "–"


def _display(field, answers, remiss, pdf):
    """(text, image_src) för ett fält. image_src är None om fältet inte är en bild."""
    key = str(field["id"])
    if key not in answers or answers[key] in ("", None):
        return MISSING, None
    value = answers[key]
    if field["kind"] == "checkbox":
        return ("Ja" if value else "Nej"), None
    if field["kind"] == "image":
        # Bara bilagor som hänger på JUST denna remiss - annars kunde ett manipulerat
        # svar bädda in någon annans fil i PDF:en utan behörighetskontroll.
        # save_answers sparar alltid ett rent int-id; allt annat (bool, float, sträng) är korrupt.
        if type(value) is not int:
            return MISSING, None
        att = (attachments_for(remiss).filter(pk=value, kind="image")
               .select_related("stored_file").first())
        if att is None:
            return MISSING, None
        if not pdf:
            return att.filename, reverse("files:download", args=[att.pk]) + "?inline=1"
        # PDF: bädda in bytes som data:-URI, så xhtml2pdf aldrig läser från disk eller nät.
        sf = att.stored_file
        try:
            with sf.file.open("rb") as fh:
                data = base64.b64encode(fh.read()).decode()
        except FileNotFoundError:
            return MISSING, None
        return att.filename, f"data:{sf.mime_type};base64,{data}"
    return value, None


@register.inclusion_tag("remisstemplates/_filled.html")
def filled(remiss, pdf=False):
    """{% filled remiss %} - skrivskyddad visning av remiss.mall_data = {"mall": ..., "svar": ...}."""
    data = remiss.mall_data or {}
    snapshot = data.get("mall") or {}
    answers = data.get("svar") or {}
    sections = []
    for section in snapshot.get("sections", []):
        rows = []
        for f in section.get("fields", []):
            text, src = _display(f, answers, remiss, pdf)
            rows.append({"label": f["label"], "text": text, "image_src": src})
        sections.append({"heading": section["heading"], "rows": rows})
    return {"name": snapshot.get("name", ""), "sections": sections}
