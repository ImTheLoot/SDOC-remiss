import io

from django.core.files.base import ContentFile
from django.template.loader import render_to_string
from xhtml2pdf import pisa

from audit.logg import logga
from audit.models import Aktivitet
from files.services import attach


def _link_callback(uri, rel):
    """Bilder bäddas in som data:-URI:er. Allt annat (nätet, disken) blockeras."""
    return uri if uri.startswith("data:") else ""


def export_pdf(remiss, *, user):
    """Rendera remissen (remiss.mall + svar i mall_data) till PDF, spara som bilaga och logga. Returnerar Attachment."""
    html = render_to_string("remisstemplates/pdf.html", {"remiss": remiss})
    buf = io.BytesIO()
    result = pisa.CreatePDF(html, dest=buf, encoding="utf-8", link_callback=_link_callback)
    if result.err:
        raise RuntimeError("PDF render failed")
    att = attach(
        ContentFile(buf.getvalue(), name=f"remiss-{remiss.pk}.pdf"),
        remiss=remiss, attached_by=user, kind="pdf",
    )
    logga(Aktivitet.Handelse.PDF_EXPORTERAD, anvandare=user, remiss=remiss)
    return att
