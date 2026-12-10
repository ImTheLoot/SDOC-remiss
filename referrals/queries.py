"""Listor över remisser: remisskorg, mina ärenden, utkast, skickade osv.

Här ändras ingenting, funktionerna hämtar bara. De returnerar QuerySets,
så att en vy kan filtrera, sortera eller dela upp i sidor vidare.

Varje remiss i remisskorgen får två extra värden:
- remiss.frist: senaste tidpunkt patienten ska ha setts, utifrån prioritet
- remiss.olast: True om användaren inte har öppnat den sedan senaste leveransen
"""

import re
from datetime import timedelta

from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    DateTimeField,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.models import Grupp

from .models import Omnamnande, Oppning, Remiss, Svar
from .services import EjBehorig

S = Remiss.Status
P = Remiss.Prioritet

# Hur snart patienten ska ses, räknat från när remissen skickades.
# OBS: platshållare tills verksamheten bestämt riktiga tider.
FRIST = {
    P.PRIO_1: timedelta(days=7),
    P.PRIO_2: timedelta(days=30),
    P.PRIO_3: timedelta(days=90),
    "": timedelta(days=14),  # Saknar prio: mottagaren har inte bedömt den än
}

AVSLUTADE = [S.BESVARAD, S.AVVISAD]

# Remisskorgens flikar -> vilka statusar som visas där
FLIKAR = {
    "inkomna": [S.LEVERERAD, S.OPPNAD],
    "pagaende": [S.KOMPLETTERING],
    "vantelista": [S.VANTELISTA],
    "besvarade": [S.BESVARAD, S.AVVISAD],
}

# Sorteringsval -> order_by
SORTERINGAR = {
    "frist": ["frist"],  # mest brådskande först (standard)
    "nyast": ["-skickat"],
    "aldst": ["skickat"],
    "prioritet": ["prio_ordning", "frist"],
}

SAKNAR_PRIO = "saknar"  # värdet för filtret "Saknar prio"


# ---------------------------------------------------------------------------
# Byggstenar
# ---------------------------------------------------------------------------

def _bas(qs):
    """Hämtar det som listan visar i samma fråga, i stället för en fråga per rad."""
    return qs.select_related(
        "patient", "avsandare", "mottagare_grupp", "handlaggare", "mall"
    ).prefetch_related("taggar")


def med_frist(qs):
    """Lägger till remiss.frist = skickad + tiden för remissens prioritet.

    Lägger också till remiss.skickat (skickad, eller skapad för gamla rader)
    och remiss.prio_ordning (1, 2, 3, och 4 för saknar prio) för sortering.
    """
    qs = qs.annotate(skickat=Coalesce("skickad", "skapad"))
    return qs.annotate(
        frist=Case(
            *[
                When(prioritet=prio, then=ExpressionWrapper(
                    F("skickat") + tid, output_field=DateTimeField()
                ))
                for prio, tid in FRIST.items()
            ],
            output_field=DateTimeField(),
        ),
        prio_ordning=Case(
            When(prioritet="", then=Value("4")),
            default=F("prioritet"),
            output_field=CharField(),
        ),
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


def _lista(qs, anvandare):
    """Frist och oläst, mest brådskande först."""
    return med_olast(med_frist(_bas(qs)), anvandare).order_by("frist")


# ---------------------------------------------------------------------------
# Remisskorgen (mottagarens sida)
# ---------------------------------------------------------------------------

def mina_grupper(anvandare):
    """De grupper vars remisskorg användaren ser: som medlem eller via omdirigering."""
    return Grupp.objects.filter(
        Q(medlemmar=anvandare) | Q(omdirigera_till=anvandare)
    ).distinct()


def _kontrollera_grupp(grupp, anvandare):
    if not mina_grupper(anvandare).filter(pk=grupp.pk).exists():
        raise EjBehorig("Du är inte med i den här gruppen.")


def remisskorg(grupp, anvandare, flik="inkomna"):
    """En flik i gruppens remisskorg: inkomna, pagaende, vantelista eller besvarade.

    Filtrera vidare med filtrera() och sortera med sortera().
    """
    _kontrollera_grupp(grupp, anvandare)
    if flik not in FLIKAR:
        raise ValueError(f"Okänd flik: {flik!r}")
    qs = Remiss.objects.filter(mottagare_grupp=grupp, status__in=FLIKAR[flik])
    return _lista(qs, anvandare)


def antal_per_flik(grupp, anvandare):
    """Siffrorna på flikarna, t.ex. {"inkomna": 4, "pagaende": 1, ...}."""
    _kontrollera_grupp(grupp, anvandare)
    rader = (
        Remiss.objects.filter(mottagare_grupp=grupp)
        .values("status")
        .annotate(antal=Count("pk"))
    )
    per_status = {r["status"]: r["antal"] for r in rader}
    return {
        flik: sum(per_status.get(s, 0) for s in statusar)
        for flik, statusar in FLIKAR.items()
    }


def mina_arenden(anvandare, bara_aktiva=True):
    """Remisser där användaren är handläggare, i alla grupper."""
    qs = Remiss.objects.filter(handlaggare=anvandare)
    if bara_aktiva:
        qs = qs.exclude(status__in=AVSLUTADE)
    return _lista(qs, anvandare)


# ---------------------------------------------------------------------------
# Avsändarens sida
# ---------------------------------------------------------------------------

def utkast(anvandare):
    """Användarens sparade utkast, senast ändrade först."""
    qs = Remiss.objects.filter(avsandare=anvandare, status=S.UTKAST)
    return _bas(qs).order_by("-uppdaterad")


def skickade(anvandare):
    """Remisser användaren har skickat, nyast först, med markering för nya svar."""
    qs = Remiss.objects.filter(avsandare=anvandare).exclude(status=S.UTKAST)
    return med_nytt_svar(med_frist(_bas(qs)), anvandare).order_by("-skickat")


def att_komplettera(anvandare):
    """Remisser där komplettering begärts av användaren eller dennes grupp."""
    qs = Remiss.objects.filter(
        Q(avsandare=anvandare) | Q(avsandare_grupp__medlemmar=anvandare),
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
    """Patientvyn: alla skickade remisser som gäller patienten, oavsett avsändare."""
    qs = Remiss.objects.filter(patient__konto=anvandare).exclude(status=S.UTKAST)
    return _bas(qs).order_by("-skapad")


def filtrera(qs, anvandare=None, handlaggare=None, prioritet=None, dagar=None,
             sok=None, taggar=None, status=None):
    """Remisskorgens filter. Tomma värden betyder 'filtrera inte på det'.

    handlaggare: "mina" (kräver anvandare) eller "otilldelade". Tomt = Alla.
    prioritet:   "1", "2", "3" eller "saknar" (Saknar prio).
    dagar:       7, 30 eller 90 = skickade de senaste så många dagarna.
    sok:         patientens namn, personnummer, remissnummer eller anledning.
    taggar:      remisser som har minst en av taggarna.
    """
    if handlaggare == "mina":
        qs = qs.filter(handlaggare=anvandare)
    elif handlaggare == "otilldelade":
        qs = qs.filter(handlaggare__isnull=True)
    if prioritet == SAKNAR_PRIO:
        qs = qs.filter(prioritet="")
    elif prioritet:
        qs = qs.filter(prioritet=prioritet)
    if dagar:
        grans = timezone.now() - timedelta(days=int(dagar))
        qs = qs.filter(Q(skickad__gte=grans) | Q(skickad__isnull=True, skapad__gte=grans))
    if sok and sok.strip():
        qs = qs.filter(_remiss_sok(sok.strip()))
    if taggar:
        qs = qs.filter(taggar__in=taggar).distinct()
    if status:
        qs = qs.filter(status=status)
    return qs


def _remiss_sok(text):
    villkor = (
        Q(patient__fornamn__icontains=text)
        | Q(patient__efternamn__icontains=text)
        | Q(patient__personnummer__icontains=text)
        | Q(anledning__icontains=text)
    )
    nummer = re.fullmatch(r"(?:REM-\d{4}-)?0*(\d+)", text, re.IGNORECASE)
    if nummer:  # "REM-2026-00018" eller "18"
        villkor |= Q(pk=int(nummer.group(1)))
    return villkor


def sortera(qs, sortering="frist"):
    """Sortering: "frist" (standard), "nyast", "aldst" eller "prioritet".

    Listan måste ha frist (alla listor från remisskorg och mina_arenden har det).
    """
    return qs.order_by(*SORTERINGAR.get(sortering, SORTERINGAR["frist"]))


def bradska(remiss, nu=None):
    """Hur bråttom det är, för färgkodning i gränssnittet.

    Returnerar "forsenad", "snart" (mindre än en fjärdedel av tiden kvar),
    "i_tid", eller None om remissen är avslutad eller ett utkast.
    """
    if remiss.status in AVSLUTADE or remiss.status == S.UTKAST:
        return None
    nu = nu or timezone.now()
    tid = FRIST[remiss.prioritet]
    frist = getattr(remiss, "frist", None) or (remiss.skickad or remiss.skapad) + tid
    if nu > frist:
        return "forsenad"
    if frist - nu < tid / 4:
        return "snart"
    return "i_tid"
