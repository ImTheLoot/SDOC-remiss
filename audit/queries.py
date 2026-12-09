"""Vem får se vilka delar av aktivitetsloggen, och filtren på loggsidan.

- Superuser (IT/systemadmin) ser allt.
- Organisationsadmin ser sin egen organisations logg, plus allt som gäller
  remisser som personal i organisationen har skickat ("har den kommit fram?").
- Alla andra ser ingenting.
"""

import re
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from accounts.models import Grupp
from referrals.models import Remiss

from .models import Aktivitet


def far_se_logg(anvandare):
    """True om användaren får öppna aktivitetsloggen över huvud taget."""
    if not anvandare.is_authenticated or not anvandare.is_active:
        return False
    return anvandare.is_superuser or anvandare.ar_organisationsadmin


def synlig_logg(anvandare):
    """De loggrader användaren får se, nyast först."""
    qs = Aktivitet.objects.select_related("anvandare", "remiss", "organisation", "grupp")
    if not far_se_logg(anvandare):
        return qs.none()
    if anvandare.is_superuser:
        return qs
    if anvandare.organisation_id:
        egen = anvandare.organisation_id
        return qs.filter(
            Q(organisation_id=egen) | Q(remiss__avsandare__organisation_id=egen)
        )
    return qs.none()


# ---------------------------------------------------------------------------
# Loggsidans filter
# ---------------------------------------------------------------------------

def filtrera_logg(qs, anvandare=None, handelse=None, entitetstyp=None, grupp=None,
                  fran=None, till=None, dagar=None, sok=None):
    """Filtrerar loggrader. Tomma värden betyder 'filtrera inte på det'.

    anvandare:   Person-filtret (en User)
    handelse:    Händelse-filtret, ett Aktivitet.Handelse-värde
    entitetstyp: Entitetstyp-filtret, ett Aktivitet.Entitetstyp-värde
    grupp:       Grupp-filtret (en Grupp)
    fran/till:   datum (datetime.date), räknas med, alltså hela dagen
    dagar:       Tidsintervall-filtret, t.ex. 7 = senaste 7 dagarna
    sok:         sökrutan: händelse, beskrivning, användare eller remissnummer
    """
    if anvandare:
        qs = qs.filter(anvandare=anvandare)
    if handelse:
        qs = qs.filter(handelse=handelse)
    if entitetstyp:
        qs = qs.filter(entitetstyp=entitetstyp)
    if grupp:
        qs = qs.filter(grupp=grupp)
    if fran:
        qs = qs.filter(tidpunkt__date__gte=fran)
    if till:
        qs = qs.filter(tidpunkt__date__lte=till)
    if dagar:
        qs = qs.filter(tidpunkt__gte=timezone.now() - timedelta(days=dagar))
    if sok and sok.strip():
        qs = qs.filter(_logg_sok(sok.strip()))
    return qs


def _logg_sok(text):
    """Sökvillkoret för loggens sökruta."""
    # Händelser vars namn matchar, t.ex. "utlogg" hittar Utloggning
    handelser = [
        varde for varde, etikett in Aktivitet.Handelse.choices
        if text.lower() in etikett.lower()
    ]
    villkor = (
        Q(beskrivning__icontains=text)
        | Q(handelse__in=handelser)
        | Q(entitet_id__icontains=text)
        | Q(anvandare__first_name__icontains=text)
        | Q(anvandare__last_name__icontains=text)
        | Q(anvandare__email__icontains=text)
        | Q(anvandare__personnummer__icontains=text)
    )
    nummer = re.search(r"(\d+)$", text)  # REM-2026-00018 -> 18
    if nummer:
        villkor |= Q(remiss_id=int(nummer.group(1)))
    return villkor


# ---------------------------------------------------------------------------
# Adminens frågor
# ---------------------------------------------------------------------------

def remissens_tidslinje(remiss, anvandare):
    """Allt som hänt med en remiss, äldst först.

    Svarar på "har den kommit fram, vem har öppnat den och när?".
    Visar bara de rader användaren får se (se synlig_logg).
    """
    return synlig_logg(anvandare).filter(remiss=remiss).order_by("tidpunkt")


def ej_levererade(anvandare):
    """Remisser som fastnat som SKICKAD, äldst först.

    De har skickats till en grupp som ingen bevakar.
    Organisationsadmin ser de som ligger hos den egna organisationen
    (och kan flytta dem) samt de som personal i organisationen har skickat.
    """
    qs = Remiss.objects.filter(status=Remiss.Status.SKICKAD).select_related(
        "patient", "avsandare", "mottagare_grupp"
    )
    if not far_se_logg(anvandare):
        return qs.none()
    if not anvandare.is_superuser:
        if not anvandare.organisation_id:
            return qs.none()
        egen = anvandare.organisation_id
        qs = qs.filter(
            Q(mottagare_grupp__organisation_id=egen) | Q(avsandare__organisation_id=egen)
        )
    return qs.order_by("skickad")


def obevakade_grupper(anvandare):
    """Aktiva grupper där ingen aktiv person kan se remisserna.

    Ingen aktiv medlem och ingen aktiv omdirigering. Admin bör flytta
    dem till någon (sätta omdirigera_till) innan remisser fastnar.
    """
    qs = (
        Grupp.objects.filter(ar_aktiv=True)
        .exclude(medlemmar__is_active=True)
        .filter(Q(omdirigera_till__isnull=True) | Q(omdirigera_till__is_active=False))
        .select_related("organisation")
    )
    if not far_se_logg(anvandare):
        return qs.none()
    if not anvandare.is_superuser:
        if not anvandare.organisation_id:
            return qs.none()
        qs = qs.filter(organisation_id=anvandare.organisation_id)
    return qs.order_by("namn")
