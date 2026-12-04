import hashlib
import mimetypes
import os

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404

from activitylog.services import log
from activitylog.verbs import FILE_MISSING, FILE_REMOVED, FILE_UPLOADED

from .models import Attachment, StoredFile

ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "docx", "txt"}
IMAGE_EXTENSIONS = sorted(ALLOWED_EXTENSIONS & {"jpg", "jpeg", "png"})
INLINE_TYPES = {"image/jpeg", "image/png", "application/pdf"}


def validate_size(f):
    """Gemensam storleksregel - används av store() och av formulär som ska fela innan något sparas."""
    if f.size > settings.FILES_MAX_UPLOAD_SIZE:
        raise ValidationError("Filen är för stor.")


def _sha256(f):
    """Hasha filen i småbitar så även 300-sidiga journaler inte laddas in i minnet."""
    h = hashlib.sha256()
    for chunk in f.chunks():
        h.update(chunk)
    f.seek(0)
    return h.hexdigest()


def _clean_name(f):
    return os.path.basename(getattr(f, "name", "") or "")


def store(uploaded_file, *, uploaded_by=None):
    """Validera och spara en fil på disk + metadata i DB. Dedupar på innehåll (sha256)."""
    name = _clean_name(uploaded_file)
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(f"Filtypen '.{ext}' är inte tillåten.")
    validate_size(uploaded_file)
    uploaded_file.name = name  # basename: storage vägrar '../'

    digest = _sha256(uploaded_file)
    existing = StoredFile.objects.filter(sha256=digest).first()
    if existing:
        if not existing.file.storage.exists(existing.file.name):
            # Raden finns men filen har försvunnit från disk: läk den med det nya (identiska) innehållet.
            existing.file.save(name, uploaded_file, save=True)
        return existing
    stored = StoredFile(
        mime_type=mimetypes.guess_type(name)[0] or "application/octet-stream",
        size=uploaded_file.size,
        sha256=digest,
        uploaded_by=uploaded_by,
    )
    stored.file.save(name, uploaded_file, save=False)
    try:
        with transaction.atomic():
            stored.save()
        return stored
    except IntegrityError:  # samma fil laddades upp samtidigt - städa bort vår kopia på disk
        stored.file.storage.delete(stored.file.name)
        return StoredFile.objects.get(sha256=digest)


def _fit(name, max_length=255):
    """Korta ett filnamn till max_length men behåll filändelsen."""
    if len(name) <= max_length:
        return name
    root, ext = os.path.splitext(name)
    if len(ext) >= max_length:
        return name[:max_length]
    return root[: max_length - len(ext)] + ext


def attach(file_or_stored, *, to, attached_by=None, kind="", filename=None):
    """Koppla en fil till VILKET objekt som helst (remiss, journal, användare...)."""
    if isinstance(file_or_stored, StoredFile):
        if not filename:
            raise ValueError("filename krävs när en StoredFile kopplas.")
        stored = file_or_stored
    else:
        filename = filename or _clean_name(file_or_stored)
        stored = store(file_or_stored, uploaded_by=attached_by)
    filename = _fit(filename)
    attachment = Attachment.objects.create(
        stored_file=stored,
        filename=filename,
        content_type=ContentType.objects.get_for_model(to),
        object_id=to.pk,
        kind=kind,
        attached_by=attached_by,
    )
    log(attached_by, FILE_UPLOADED, target=to, attachment=attachment.pk, filename=filename)
    return attachment


def attachments_for(obj):
    """Alla (ej borttagna) filer som hänger på ett objekt."""
    ct = ContentType.objects.get_for_model(obj)
    return Attachment.objects.filter(content_type=ct, object_id=obj.pk, is_removed=False)


def remove(attachment, *, by):
    """Mjuk borttagning - filen ligger kvar på disk, kopplingen döljs."""
    attachment.is_removed = True
    attachment.save(update_fields=["is_removed"])
    log(by, FILE_REMOVED, target=attachment.target, attachment=attachment.pk)


def download_response(attachment, *, inline=False):
    """Strömmad nedladdning - laddar inte hela filen i minnet."""
    sf = attachment.stored_file
    try:
        fh = sf.file.open("rb")
    except FileNotFoundError:
        log(None, FILE_MISSING, target=attachment.target, attachment=attachment.pk)
        raise Http404("Filen saknas.")
    return FileResponse(
        fh,
        as_attachment=not (inline and sf.mime_type in INLINE_TYPES),
        filename=attachment.filename,
        content_type=sf.mime_type,
    )
