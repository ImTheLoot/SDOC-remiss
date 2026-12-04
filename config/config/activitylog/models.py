from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class EventQuerySet(models.QuerySet):
    """Spärrar mass-ändring/radering - Model.save/delete-spärren räcker inte för querysets."""
    def update(self, **kwargs):
        raise RuntimeError("Event är append-only och kan inte ändras.")

    def bulk_update(self, *args, **kwargs):
        raise RuntimeError("Event är append-only och kan inte ändras.")

    def delete(self):
        raise RuntimeError("Event är append-only och kan inte raderas.")


class Event(models.Model):
    """En rad i aktivitetsloggen. Append-only: skrivs en gång, ändras aldrig."""
    # PROTECT: en användare med loggade händelser kan inte raderas (inaktivera istället),
    # annars skulle "vem" tyst försvinna ur granskningsloggen.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.PROTECT, related_name="events",
    )
    verb = models.CharField(max_length=50)   # se verbs.py

    # PROTECT även här: remove_stale_contenttypes vägrar radera en typ som har loggade händelser.
    content_type = models.ForeignKey(
        ContentType, null=True, blank=True, on_delete=models.PROTECT,
    )
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    target = GenericForeignKey("content_type", "object_id")

    metadata = models.JSONField(default=dict, blank=True)   # ip, filnamn, inkorg...
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = EventQuerySet.as_manager()

    class Meta:
        base_manager_name = "objects"  # även Event._base_manager får spärren
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("Event är append-only och kan inte ändras.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Event är append-only och kan inte raderas.")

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
