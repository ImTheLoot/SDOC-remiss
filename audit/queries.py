"""Vem får se vilka delar av aktivitetsloggen.

- Superuser (IT/systemadmin) ser allt.
- Verksamhetsadmin ser sin egen verksamhets logg, plus allt som gäller
  remisser som personal i verksamheten har skickat ("har den kommit fram?").
- Alla andra ser ingenting.
"""

from django.db.models import Q

from accounts.models import Inkorg
from referrals.models import Remiss

from .models import Aktivitet


def far_se_logg(anvandare):
    """True om användaren får öppna aktivitetsloggen över huvud taget."""
    if not anvandare.is_authenticated or not anvandare.is_active:
        return False
    return anvandare.is_superuser or anvandare.ar_verksamhetsadmin


def synlig_logg(anvandare):
    """De loggrader användaren får se, nyast först."""
    qs = Aktivitet.objects.select_related("anvandare", "remiss", "verksamhet")
    if not far_se_logg(anvandare):
        return qs.none()
    if anvandare.is_superuser:
        return qs
    if anvandare.verksamhet_id:
        egen = anvandare.verksamhet_id
        return qs.filter(
            Q(verksamhet_id=egen) | Q(remiss__avsandare__verksamhet_id=egen)
        )
    return qs.none()


# ---------------------------------------------------------------------------
# Adminens frågor
# ---------------------------------------------------------------------------

def remissens_tidslinje(remiss, anvandare):
    """Allt som hänt med en remiss, äldst först.

    Svarar på "har den kommit fram, vem har öppnat den och när?".
    Visar bara de rader användaren får se (se synlig_logg).
    """
    return synlig_logg(anvandare).filter(remiss=remiss).order_by("tidpunkt")


def filtrera_logg(qs, anvandare=None, handelse=None, fran=None, till=None):
    """Filtrerar loggrader. Tomma värden betyder 'filtrera inte på det'.

    fran/till är datum (datetime.date) och räknas med, alltså hela dagen.
    """
    if anvandare:
        qs = qs.filter(anvandare=anvandare)
    if handelse:
        qs = qs.filter(handelse=handelse)
    if fran:
        qs = qs.filter(tidpunkt__date__gte=fran)
    if till:
        qs = qs.filter(tidpunkt__date__lte=till)
    return qs


def ej_levererade(anvandare):
    """Remisser som fastnat som SKICKAD, äldst först.

    De har skickats till en inkorg som ingen bevakar (eller en inaktiv person).
    Verksamhetsadmin ser de som ligger hos den egna verksamheten
    (och kan flytta dem) samt de som personal i verksamheten har skickat.
    """
    qs = Remiss.objects.filter(status=Remiss.Status.SKICKAD).select_related(
        "patient", "avsandare", "mottagare_inkorg", "mottagare_person"
    )
    if not far_se_logg(anvandare):
        return qs.none()
    if not anvandare.is_superuser:
        if not anvandare.verksamhet_id:
            return qs.none()
        egen = anvandare.verksamhet_id
        qs = qs.filter(
            Q(mottagare_inkorg__verksamhet_id=egen)
            | Q(mottagare_person__verksamhet_id=egen)
            | Q(avsandare__verksamhet_id=egen)
        )
    return qs.order_by("skapad")


def obevakade_inkorgar(anvandare):
    """Inkorgar där ingen aktiv person kan se remisserna.

    Ingen aktiv medlem och ingen aktiv omdirigering. Admin bör flytta
    dem till någon (sätta omdirigera_till) innan remisser fastnar.
    """
    qs = (
        Inkorg.objects.exclude(medlemmar__is_active=True)
        .filter(Q(omdirigera_till__isnull=True) | Q(omdirigera_till__is_active=False))
        .select_related("verksamhet")
    )
    if not far_se_logg(anvandare):
        return qs.none()
    if not anvandare.is_superuser:
        if not anvandare.verksamhet_id:
            return qs.none()
        qs = qs.filter(verksamhet_id=anvandare.verksamhet_id)
    return qs.order_by("namn")