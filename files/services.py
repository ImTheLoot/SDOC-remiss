import hashlib

from django.contrib.contenttypes.models import ContentType
from django.http import FileResponse

from .models import StoredFile, Attachment


def _sha256(f):
    """Hasha filen i småbitar så även 300-sidiga journaler inte laddas in i minnet."""
    h = hashlib.sha256()
    for chunk in f.chunks():
        h.update(chunk)
    f.seek(0)
    return h.hexdigest()


def store(uploaded_file, *, uploaded_by=None):
    """Spara en uppladdad fil på disk + metadata i DB. Dedupar på innehåll (sha256)."""
    digest = _sha256(uploaded_file)
    existing = StoredFile.objects.filter(sha256=digest).first()
    if existing:
        return existing
    return StoredFile.objects.create(
        file=uploaded_file,
        original_name=getattr(uploaded_file, "name", "unnamed"),
        mime_type=getattr(uploaded_file, "content_type", "") or "",
        size=uploaded_file.size,
        sha256=digest,
        uploaded_by=uploaded_by,
    )


def attach(file_or_stored, *, to, attached_by=None, kind=""):
    """Koppla en fil till VILKET objekt som helst (remiss, journal, användare...)."""
    stored = (
        file_or_stored
        if isinstance(file_or_stored, StoredFile)
        else store(file_or_stored, uploaded_by=attached_by)
    )
    return Attachment.objects.create(
        stored_file=stored,
        content_type=ContentType.objects.get_for_model(to),
        object_id=to.pk,
        kind=kind,
        attached_by=attached_by,
    )


def attachments_for(obj):
    """Alla (ej borttagna) filer som hänger på ett objekt."""
    ct = ContentType.objects.get_for_model(obj)
    return Attachment.objects.filter(content_type=ct, object_id=obj.pk, is_removed=False)


def download_response(attachment):
    """Strömmad nedladdning - laddar inte hela filen i minnet."""
    sf = attachment.stored_file
    return FileResponse(sf.file.open("rb"), as_attachment=True, filename=sf.original_name)
