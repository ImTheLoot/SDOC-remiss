from django import template
from django.conf import settings
from django.contrib.contenttypes.models import ContentType

from files.services import INLINE_TYPES, attachments_for

register = template.Library()


@register.simple_tag
def files_for(obj):
    """{% files_for obj as info %} -> info.attachments, info.ct_id, info.inline_types, info.can_upload"""
    ct = ContentType.objects.get_for_model(obj)
    return {
        "can_upload": f"{ct.app_label}.{ct.model}" in settings.FILES_UPLOAD_TARGETS,
        "attachments": attachments_for(obj).select_related("stored_file"),
        "ct_id": ct.pk,
        "inline_types": INLINE_TYPES,
    }
