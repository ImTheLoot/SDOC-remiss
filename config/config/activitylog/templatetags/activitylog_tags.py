from django import template

from activitylog.services import history, receipts_for

register = template.Library()


@register.inclusion_tag("activitylog/_history.html")
def history_for(obj):
    """{% history_for remiss %} - anroparen MÅSTE redan ha kört require_view."""
    return {
        "events": history(obj).select_related("actor"),
        "receipts": receipts_for(obj).select_related("user"),
    }
