from django import template

from files.services import INLINE_TYPES, attachments_for

register = template.Library()


@register.simple_tag
def files_for(remiss):
    """{% files_for remiss as info %} -> info.attachments, info.inline_types"""
    return {
        "attachments": attachments_for(remiss).select_related("stored_file"),
        "inline_types": INLINE_TYPES,
    }
