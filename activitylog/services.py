from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from .models import Event, ReadReceipt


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
    """Markera att något kommit fram till en användare."""
    receipt = _receipt(target, user)
    if receipt.delivered_at is None:
        receipt.delivered_at = timezone.now()
        receipt.save(update_fields=["delivered_at"])
    log(None, "delivered", target=target, to_user=user.pk)
    return receipt


def mark_opened(target, user):
    """Markera att en användare öppnat något (vem + när + hur många gånger)."""
    receipt = _receipt(target, user)
    if receipt.first_opened_at is None:
        receipt.first_opened_at = timezone.now()
    receipt.open_count += 1
    receipt.save(update_fields=["first_opened_at", "open_count"])
    log(user, "opened", target=target)
    return receipt


def history(target):
    """Hela händelsehistoriken för ett objekt (nyast först)."""
    ct = ContentType.objects.get_for_model(target)
    return Event.objects.filter(content_type=ct, object_id=target.pk)


def receipts_for(target):
    """Lässtatus per mottagare för ett objekt."""
    ct = ContentType.objects.get_for_model(target)
    return ReadReceipt.objects.filter(content_type=ct, object_id=target.pk)
