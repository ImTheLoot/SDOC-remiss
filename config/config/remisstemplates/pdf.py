import io
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.template.loader import render_to_string
from xhtml2pdf import pisa

from activitylog.services import log
from activitylog.verbs import PDF_EXPORTED
from files.services import attach


def _link_callback(uri, rel):
    """Låt xhtml2pdf bara läsa filer inifrån MEDIA_ROOT - aldrig nätet eller resten av disken."""
    try:
        path = Path(uri).resolve()
        path.relative_to(Path(settings.MEDIA_ROOT).resolve())
    except (ValueError, OSError):
        return ""
    return str(path) if path.is_file() else ""


def export_pdf(remiss, *, user):
    """Rendera remissen (snapshot + svar) till PDF, spara som bilaga och logga. Returnerar Attachment."""
    html = render_to_string("remisstemplates/pdf.html", {
        "snapshot": remiss.template_snapshot,
        "answers": remiss.answers,
        "remiss": remiss,
    })
    buf = io.BytesIO()
    result = pisa.CreatePDF(html, dest=buf, encoding="utf-8", link_callback=_link_callback)
    if result.err:
        raise RuntimeError("PDF render failed")
    att = attach(
        ContentFile(buf.getvalue(), name=f"remiss-{remiss.pk}.pdf"),
        to=remiss, attached_by=user, kind="pdf",
    )
    log(user, PDF_EXPORTED, target=remiss, attachment=att.pk)
    return att
