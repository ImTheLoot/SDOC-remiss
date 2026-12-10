"""Loggar ändringar som görs i Django admin till aktivitetsloggen.

Django admin anropar log_addition, log_change och log_deletions varje gång
något läggs till, ändras eller raderas. Mixinen fångar de anropen och
skriver även en rad i vår egen aktivitetslogg, så att organisationsadmin
ser allt på ett ställe.

Användning: lägg mixinen FÖRST i arvslistan.
    class GruppAdmin(LoggaAdminMixin, admin.ModelAdmin): ...
"""

from accounts.models import Grupp, Organisation
from referrals.models import Remiss

from .logg import logga
from .models import Aktivitet


def _remiss_for(obj):
    """Remissen ändringen gäller, om någon (t.ex. för Svar och Vidarebefordran)."""
    if isinstance(obj, Remiss):
        return obj
    remiss = getattr(obj, "remiss", None)
    return remiss if isinstance(remiss, Remiss) else None


def _organisation_for(obj, remiss, admin_anvandare):
    """Vilken organisations logg ändringen hör till."""
    if isinstance(obj, Organisation):
        return obj
    if remiss is not None:
        return remiss.mottagande_organisation
    organisation = getattr(obj, "organisation", None)  # User, Grupp, Tagg, Remissmall
    if isinstance(organisation, Organisation):
        return organisation
    return admin_anvandare.organisation  # t.ex. Patient, som saknar organisation


class LoggaAdminMixin:
    def _logga_admin(self, request, obj, text):
        remiss = _remiss_for(obj)
        logga(
            Aktivitet.Handelse.ANDRAD_AV_ADMIN,
            request.user,
            remiss=remiss,
            organisation=_organisation_for(obj, remiss, request.user),
            grupp=obj if isinstance(obj, Grupp) else None,
            entitet=None if remiss is not None else obj,
            beskrivning=text,
        )

    def log_addition(self, request, obj, message):
        post = super().log_addition(request, obj, message)
        self._logga_admin(request, obj, f"Lade till {obj._meta.verbose_name} '{obj}'")
        return post

    def log_change(self, request, obj, message):
        post = super().log_change(request, obj, message)
        detaljer = post.get_change_message() if post else ""
        self._logga_admin(
            request, obj, f"Ändrade {obj._meta.verbose_name} '{obj}'. {detaljer}".strip()
        )
        return post

    def log_deletions(self, request, queryset):
        # Anropas innan objekten raderas, så de finns fortfarande här
        poster = super().log_deletions(request, queryset)
        for obj in queryset:
            self._logga_admin(request, obj, f"Raderade {obj._meta.verbose_name} '{obj}'")
        return poster
