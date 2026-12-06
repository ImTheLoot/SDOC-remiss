"""Listor över remisser: inkorgar, skickade, att komplettera osv.

Här ändras ingenting, funktionerna hämtar bara. De returnerar QuerySets,
så att en vy kan filtrera, sortera eller dela upp i sidor vidare.

Varje remiss i en inkorgslista får två extra värden:
- remiss.frist: senaste tidpunkt patienten ska ha setts, utifrån prioritet
- remiss.olast: True om användaren inte har öppnat den sedan senaste leveransen
"""

from datetime import timedelta

from django.db.models import (
    BooleanField,
    Case,
    DateTimeField,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.utils import timezone

from accounts.models import Inkorg

from .models import Omnamnande, Oppning, Remiss, Svar
from .services import EjBehorig

S = Remiss.Status
P = Remiss.Prioritet

# Hur snart patienten ska ses, räknat från när remissen skapades.
# Samma tider som i Prioritet-etiketterna i models.py.
FRIST = {
    P.AKUT: timedelta(days=1),
    P.HOG: timedelta(weeks=1),
    P.NORMAL: timedelta(days=30),
    P.LAG: timedelta(days=90),
}

AVSLUTADE = [S.BESVARAD, S.AVVISAD]


# ---------------------------------------------------------------------------
# Byggstenar
# ---------------------------------------------------------------------------

def _bas(qs):
    """Hämtar det som listan visar i samma fråga, i stället för en fråga per rad."""
    return qs.select_related(
        "patient", "avsandare", "mottagare_person", "mottagare_inkorg"
    ).prefetch_related("taggar")


def med_frist(qs):
    """Lägger till remiss.frist = skapad + tiden för remissens prioritet."""
    return qs.annotate(
        frist=Case(
            *[
                When(prioritet=prio, then=ExpressionWrapper(
                    F("skapad") + tid, output_field=DateTimeField()
                ))
                for prio, tid in FRIST.items()
            ],
            output_field=DateTimeField(),
        )
    )


def med_olast(qs, anvandare):
    """Lägger till remiss.olast för den här användaren.

    Oläst = levererad, och användaren har inte öppnat den sedan dess.
    """
    min_senaste = Oppning.objects.filter(
        remiss=OuterRef("pk"), anvandare=anvandare
    ).values("senast_oppnad")[:1]
    return qs.annotate(min_senaste_oppning=Subquery(min_senaste)).annotate(
        olast=Case(
            When(
                Q(levererad__isnull=False)
                & (
                    Q(min_senaste_oppning__isnull=True)
                    | Q(min_senaste_oppning__lt=F("levererad"))
                ),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        )
    )


def med_nytt_svar(qs, anvandare):
    """Lägger till remiss.nytt_svar: någon annan har svarat sedan användaren tittade."""
    senaste_svar = (
        Svar.objects.filter(remiss=OuterRef("pk"))
        .exclude(forfattare=anvandare)
        .order_by("-skapad")
        .values("skapad")[:1]
    )
    min_senaste = Oppning.objects.filter(
        remiss=OuterRef("pk"), anvandare=anvandare
    ).values("senast_oppnad")[:1]
    return qs.annotate(
        senaste_svar=Subquery(senaste_svar),
        min_senaste_oppning=Subquery(min_senaste),
    ).annotate(
        nytt_svar=Case(
            When(
                Q(senaste_svar__isnull=False)
                & (
                    Q(min_senaste_oppning__isnull=True)
                    | Q(min_senaste_oppning__lt=F("senaste_svar"))
                ),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        )
    )


def _inkorgslista(qs, anvandare, bara_aktiva):
    """Gemensamt för personlig och delad inkorg: mest brådskande först."""
    if bara_aktiva:
        qs = qs.exclude(status__in=AVSLUTADE)
    return med_olast(med_frist(_bas(qs)), anvandare).order_by("frist")


# ---------------------------------------------------------------------------
# Inkorgar (mottagarens sida)
# ---------------------------------------------------------------------------

def mina_inkorgar(anvandare):
    """De delade inkorgar användaren bevakar: som medlem eller via omdirigering."""
    return Inkorg.objects.filter(
        Q(medlemmar=anvandare) | Q(omdirigera_till=anvandare)
    ).distinct()


def personlig_inkorg(anvandare, bara_aktiva=True):
    """Remisser skickade direkt till användaren."""
    return _inkorgslista(
        Remiss.objects.filter(mottagare_person=anvandare), anvandare, bara_aktiva
    )


def delad_inkorg(inkorg, anvandare, bara_aktiva=True):
    """Remisser i en delad inkorg. Bara de som bevakar inkorgen får se den."""
    if not mina_inkorgar(anvandare).filter(pk=inkorg.pk).exists():
        raise EjBehorig("Du bevakar inte den här inkorgen.")
    return _inkorgslista(
        Remiss.objects.filter(mottagare_inkorg=inkorg), anvandare, bara_aktiva
    )


# ---------------------------------------------------------------------------
# Avsändarens sida
# ---------------------------------------------------------------------------

def skickade(anvandare):
    """Remisser användaren har skickat, nyast först, med markering för nya svar."""
    qs = Remiss.objects.filter(avsandare=anvandare)
    return med_nytt_svar(med_frist(_bas(qs)), anvandare).order_by("-skapad")


def att_komplettera(anvandare):
    """Remisser där komplettering begärts av användaren eller dennes avdelning."""
    qs = Remiss.objects.filter(
        Q(avsandare=anvandare) | Q(avsandare_inkorg__medlemmar=anvandare),
        status=S.KOMPLETTERING,
    ).distinct()
    return med_frist(_bas(qs)).order_by("frist")


# ---------------------------------------------------------------------------
# Övrigt
# ---------------------------------------------------------------------------

def mina_omnamnanden(anvandare, bara_olasta=False):
    """Notiser när kollegor har taggat användaren, nyast först."""
    qs = Omnamnande.objects.filter(till=anvandare).select_related(
        "fran", "remiss", "remiss__patient"
    )
    if bara_olasta:
        qs = qs.filter(last=False)
    return qs


def patientens_remisser(anvandare):
    """Patientvyn: alla remisser som gäller patienten, oavsett vem som skickade."""
    qs = Remiss.objects.filter(patient__konto=anvandare)
    return _bas(qs).order_by("-skapad")


def filtrera(qs, taggar=None, prioritet=None, status=None):
    """Filtrerar en lista. Tomma värden betyder 'filtrera inte på det'.

    taggar: visar remisser som har minst en av taggarna.
    """
    if taggar:
        qs = qs.filter(taggar__in=taggar).distinct()
    if prioritet:
        qs = qs.filter(prioritet=prioritet)
    if status:
        qs = qs.filter(status=status)
    return qs


def bradska(remiss, nu=None):
    """Hur bråttom det är, för färgkodning i gränssnittet.

    Returnerar "forsenad", "snart" (mindre än en fjärdedel av tiden kvar),
    "i_tid", eller None om remissen är avslutad.
    """
    if remiss.status in AVSLUTADE:
        return None
    nu = nu or timezone.now()
    tid = FRIST[remiss.prioritet]
    frist = getattr(remiss, "frist", None) or remiss.skapad + tid
    if nu > frist:
        return "forsenad"
    if frist - nu < tid / 4:
        return "snart"
    return "i_tid"
