from django.contrib.contenttypes.models import ContentType
from django.db.models import F
from django.utils import timezone

from .models import Event, ReadReceipt
from .verbs import DELIVERED, OPENED


def log(actor, verb, target=None, **metadata):
    """Skriv en rad i aktivitetsloggen. target = vilket objekt händelsen gäller."""
    ct = ContentType.objects.get_for_model(target) if target is not None else None
    return Event.objects.create(
        actor=actor,
        verb=verb,
        content_type=ct,
        object_id=target.pk if target is not None else None,
        metadata=metadata,
    )


def _receipt(target, user):
    ct = ContentType.objects.get_for_model(target)
    receipt, _ = ReadReceipt.objects.get_or_create(
        content_type=ct, object_id=target.pk, user=user,
    )
    return receipt


def mark_delivered(target, user):
    """Markera att något kommit fram till en användare. Loggas bara första gången."""
    receipt = _receipt(target, user)
    updated = ReadReceipt.objects.filter(pk=receipt.pk, delivered_at__isnull=True).update(
        delivered_at=timezone.now()
    )
    if updated:
        log(None, DELIVERED, target=target, to_user=user.pk)
    receipt.refresh_from_db()
    return receipt


def mark_opened(target, user):
    """Markera att en användare öppnat något (vem + när + hur många gånger)."""
    receipt = _receipt(target, user)
    qs = ReadReceipt.objects.filter(pk=receipt.pk)
    qs.update(open_count=F("open_count") + 1)
    qs.filter(first_opened_at__isnull=True).update(first_opened_at=timezone.now())
    log(user, OPENED, target=target)
    receipt.refresh_from_db()
    return receipt


def history(target):
    """Hela händelsehistoriken för ett objekt (nyast först)."""
    ct = ContentType.objects.get_for_model(target)
    return Event.objects.filter(content_type=ct, object_id=target.pk)


def receipts_for(target):
    """Lässtatus per mottagare för ett objekt."""
    ct = ContentType.objects.get_for_model(target)
    return ReadReceipt.objects.filter(content_type=ct, object_id=target.pk)
