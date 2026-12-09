from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from audit.logg import logga
from audit.models import Aktivitet
from referrals.models import Remiss
from referrals.services import kan_se

from . import services
from .models import Attachment

H = Aktivitet.Handelse

# Det klienten får sätta som kind. "image"/"pdf" sätts bara av vår egen kod (save_answers, export_pdf).
UPLOAD_KINDS = {"", "journal", "bilaga"}


def _next(request):
    url = request.POST.get("next") or request.GET.get("next") or "/"
    if url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure()):
        return url
    return "/"


def _krav_kan_se(user, remiss):
    """403 + loggrad om användaren inte får se remissen (regeln: referrals.services.kan_se)."""
    if not kan_se(remiss, user):
        logga(H.ATKOMST_NEKAD, anvandare=user, remiss=remiss)
        raise PermissionDenied


def _live_attachment(att_id):
    return get_object_or_404(Attachment.objects.select_related("remiss"), pk=att_id, is_removed=False)


@login_required
@require_POST
def upload(request, remiss_id):
    remiss = get_object_or_404(Remiss, pk=remiss_id)
    _krav_kan_se(request.user, remiss)
    f = request.FILES.get("file")
    if f is None:
        return HttpResponseBadRequest("Ingen fil vald.")
    kind = request.POST.get("kind", "")
    if kind not in UPLOAD_KINDS:
        return HttpResponseBadRequest("Okänd filtyp-kategori.")
    try:
        services.attach(f, remiss=remiss, attached_by=request.user, kind=kind)
    except ValidationError as e:
        return HttpResponseBadRequest(" ".join(e.messages))
    return redirect(_next(request))


@login_required
def download(request, att_id):
    att = _live_attachment(att_id)
    _krav_kan_se(request.user, att.remiss)
    response = services.download_response(att, inline=request.GET.get("inline") == "1")
    logga(H.FIL_NEDLADDAD, anvandare=request.user, remiss=att.remiss, beskrivning=att.filename)
    return response


@login_required
@require_POST
def remove(request, att_id):
    att = _live_attachment(att_id)
    _krav_kan_se(request.user, att.remiss)
    services.remove(att, by=request.user)
    return redirect(_next(request))
