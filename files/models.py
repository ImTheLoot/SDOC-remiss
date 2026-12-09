from django.conf import settings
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
    """Länken: kopplar en StoredFile till en remiss."""
    stored_file = models.ForeignKey(
        StoredFile, on_delete=models.PROTECT, related_name="attachments",
    )
    filename = models.CharField(max_length=255, default="")   # namnet DENNA uppladdare gav filen

    remiss = models.ForeignKey(
        "referrals.Remiss", on_delete=models.PROTECT, related_name="bilagor",
    )

    kind = models.CharField(max_length=50, blank=True)   # "journal", "bilaga", "image", "pdf"
    attached_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="attachments",
    )
    attached_at = models.DateTimeField(auto_now_add=True)
    is_removed = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.filename} -> remiss #{self.remiss_id}"
