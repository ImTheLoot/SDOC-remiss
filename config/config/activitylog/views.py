from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.utils.dateparse import parse_date

from .models import Event

LIMIT = 200


@login_required
def log_list(request):
    """Global aktivitetslogg för admin. TEMPORÄRT: is_staff; avgränsas per enhet när Unit finns."""
    if not request.user.is_staff:
        raise PermissionDenied
    events = Event.objects.select_related("actor", "content_type")
    verb = request.GET.get("verb", "")
    actor = request.GET.get("actor", "")
    try:
        day = parse_date(request.GET.get("date", ""))
    except ValueError:
        day = None
    if verb:
        events = events.filter(verb=verb)
    try:
        events = events.filter(actor_id=int(actor)) if actor else events
    except ValueError:  # t.ex. "²" eller "abc" - ignorera filtret
        pass
    if day:
        events = events.filter(created_at__date=day)
    # ponytail: no pagination; add Paginator when the log outgrows 200 rows per filter
    return render(request, "activitylog/log_list.html", {
        "events": events[:LIMIT],
        "limit": LIMIT,
        "filters": {"verb": verb, "actor": actor, "date": request.GET.get("date", "")},
        "known_verbs": Event.objects.order_by().values_list("verb", flat=True).distinct(),
    })
