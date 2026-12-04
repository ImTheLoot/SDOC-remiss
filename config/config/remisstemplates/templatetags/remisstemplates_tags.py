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
        if type(value) is not int or remiss in ("", None):
            return MISSING, None
        att = (attachments_for(remiss).filter(pk=value, kind="image")
               .select_related("stored_file").first())
        if att is None:
            return MISSING, None
        # PDF: lokal sökväg (link_callback i pdf.py kontrollerar att den ligger i MEDIA_ROOT).
        src = att.stored_file.file.path if pdf else reverse("files:download", args=[att.pk]) + "?inline=1"
        return att.filename, src
    return value, None


@register.inclusion_tag("remisstemplates/_filled.html")
def filled(snapshot, answers, remiss, pdf=False):
    """{% filled remiss.template_snapshot remiss.answers remiss %} - skrivskyddad visning av en ifylld remiss."""
    answers = answers or {}
    sections = []
    for section in snapshot.get("sections", []):
        rows = []
        for f in section.get("fields", []):
            text, src = _display(f, answers, remiss, pdf)
            rows.append({"label": f["label"], "text": text, "image_src": src})
        sections.append({"heading": section["heading"], "rows": rows})
    return {"name": snapshot.get("name", ""), "sections": sections}
