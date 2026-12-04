from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.permissions import require_view
from activitylog.services import log
from activitylog.verbs import FILE_DOWNLOADED

from . import services
from .models import Attachment


def _next(request):
    url = request.POST.get("next") or request.GET.get("next") or "/"
    if url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure()):
        return url
    return "/"


def _live_attachment(att_id):
    return get_object_or_404(Attachment, pk=att_id, is_removed=False)


# Det klienten får sätta som kind. "image"/"pdf" sätts bara av vår egen kod (save_answers, export_pdf).
UPLOAD_KINDS = {"", "journal", "bilaga"}


def _upload_target(ct_id, obj_id):
    """Bara modeller i settings.FILES_UPLOAD_TARGETS ("app_label.model") kan ta emot uppladdningar."""
    try:
        ct = ContentType.objects.get_for_id(ct_id)
    except ContentType.DoesNotExist:
        raise Http404
    model = ct.model_class()
    if model is None or f"{ct.app_label}.{ct.model}" not in settings.FILES_UPLOAD_TARGETS:
        raise Http404
    try:
        return model._default_manager.get(pk=obj_id)
    except (ObjectDoesNotExist, ValueError):
        raise Http404


@login_required
@require_POST
def upload(request, ct_id, obj_id):
    target = _upload_target(ct_id, obj_id)
    require_view(request.user, target)
    f = request.FILES.get("file")
    if f is None:
        return HttpResponseBadRequest("Ingen fil vald.")
    kind = request.POST.get("kind", "")
    if kind not in UPLOAD_KINDS:
        return HttpResponseBadRequest("Okänd filtyp-kategori.")
    try:
        services.attach(f, to=target, attached_by=request.user, kind=kind)
    except ValidationError as e:
        return HttpResponseBadRequest(" ".join(e.messages))
    return redirect(_next(request))


@login_required
def download(request, att_id):
    att = _live_attachment(att_id)
    require_view(request.user, att.target)
    response = services.download_response(att, inline=request.GET.get("inline") == "1")
    log(request.user, FILE_DOWNLOADED, target=att.target, attachment=att.pk)
    return response


@login_required
@require_POST
def remove(request, att_id):
    att = _live_attachment(att_id)
    require_view(request.user, att.target)
    services.remove(att, by=request.user)
    return redirect(_next(request))
