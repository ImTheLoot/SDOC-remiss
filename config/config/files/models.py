from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class StoredFile(models.Model):
    """Själva filen på disk - sparas EN gång per unikt innehåll (dedup via sha256)."""
    file = models.FileField(upload_to="files/%Y/%m/")
    mime_type = models.CharField(max_length=100, blank=True)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, unique=True, db_index=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="uploaded_files",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.sha256[:12]} ({self.size} B)"


class Attachment(models.Model):
    """Länken: kopplar en StoredFile till vilket objekt som helst (remiss, journal...)."""
    stored_file = models.ForeignKey(
        StoredFile, on_delete=models.PROTECT, related_name="attachments",
    )
    filename = models.CharField(max_length=255, default="")   # namnet DENNA uppladdare gav filen

    # Generisk koppling - därför behöver vi INTE känna till remiss-modellen.
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    target = GenericForeignKey("content_type", "object_id")

    kind = models.CharField(max_length=50, blank=True)   # "journal", "bild", "bilaga"
    attached_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="attachments",
    )
    attached_at = models.DateTimeField(auto_now_add=True)
    is_removed = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return f"{self.filename} ->{self.content_type} #{self.object_id}"
