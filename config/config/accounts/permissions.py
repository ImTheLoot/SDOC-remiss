from django.core.exceptions import PermissionDenied

from activitylog.services import log
from activitylog.verbs import ACCESS_DENIED


def can_view(user, obj):
    """Får användaren se obj (remiss, journal, fil...)?

    TEMPORÄR: bara personal. Teamet ersätter med riktiga regler
    (inkorg, grupp, enhet, patientens egna remisser).
    """
    return user.is_authenticated and user.is_staff


def require_view(user, obj):
    """Släpp igenom eller logga nekad åtkomst och kasta PermissionDenied."""
    if not can_view(user, obj):
        log(user if user.is_authenticated else None, ACCESS_DENIED, target=obj)
        raise PermissionDenied
