from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class Event(models.Model):
    """En rad i aktivitetsloggen. Append-only: skrivs en gång, ändras aldrig."""
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="events",
    )
    verb = models.CharField(max_length=50)   # "remiss.delivered", "remiss.opened", "file.downloaded"

    content_type = models.ForeignKey(
        ContentType, null=True, blank=True, on_delete=models.SET_NULL,
    )
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    target = GenericForeignKey("content_type", "object_id")

    metadata = models.JSONField(default=dict, blank=True)   # ip, filnamn, inkorg...
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return f"{self.verb} @ {self.created_at:%Y-%m-%d %H:%M}"


class ReadReceipt(models.Model):
    """Snabb lässtatus per mottagare: kommit fram? öppnad? när? hur många gånger?"""
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    target = GenericForeignKey("content_type", "object_id")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="receipts",
    )
    delivered_at = models.DateTimeField(null=True, blank=True)
    first_opened_at = models.DateTimeField(null=True, blank=True)
    open_count = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("content_type", "object_id", "user")

    def __str__(self):
        return f"{self.user} / {self.content_type} #{self.object_id}"
