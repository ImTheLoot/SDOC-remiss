"""Det man kan göra med en remiss: skicka, öppna, svara, avvisa osv.

Varje åtgärd är en funktion här. Vyer och API anropar dessa funktioner
i stället för att ändra Remiss direkt, så att regler och aktivitetslogg
alltid följs.
"""

from django.db import transaction
from django.utils import timezone

from accounts.models import Inkorg
from audit.models import Aktivitet

from .models import Omnamnande, Oppning, Remiss, Svar, Vidarebefordran

S = Remiss.Status  # kortare att skriva: S.OPPNAD i stället för Remiss.Status.OPPNAD
H = Aktivitet.Handelse  # kortare: H.LEVERERAD

class OgiltigStatus(Exception):
    """Åtgärden är inte tillåten i remissens nuvarande status."""

class EjBehorig(Exception):
    """Användaren får inte göra den här åtgärden."""

# Vilka statusar varje åtgärd får utgå från.
# Det här är statusdiagrammet i kodform, ändra här om reglerna ändras.
TILLATNA_FRAN = {
    "besvara": {S.OPPNAD},
    "avvisa": {S.OPPNAD},
    "begar_komplettering": {S.OPPNAD},
    "komplettera": {S.KOMPLETTERING},
    "vidarebefordra": {S.OPPNAD},
}


def kontrollera_status(remiss, atgard):
    """Kastar OgiltigStatus om åtgärden inte får göras just nu."""
    if remiss.status not in TILLATNA_FRAN[atgard]:
        raise OgiltigStatus(
            f"Kan inte {atgard.replace('_', ' ')} en remiss med status "
            f"'{remiss.get_status_display()}'."
        )

# ---------------------------------------------------------------------------
# Hjälpfunktioner
# ---------------------------------------------------------------------------

def mottagande_verksamhet(remiss):
    """Verksamheten som tar emot remissen (för aktivitetsloggen)."""
    if remiss.mottagare_inkorg_id:
        return remiss.mottagare_inkorg.verksamhet
    return remiss.mottagare_person.verksamhet


def logga(handelse, anvandare, remiss, beskrivning=""):
    """Skriver en rad i aktivitetsloggen. anvandare=None betyder systemet."""
    Aktivitet.objects.create(
        handelse=handelse,
        anvandare=anvandare,
        remiss=remiss,
        verksamhet=mottagande_verksamhet(remiss),
        beskrivning=beskrivning,
    )


def ar_bevakad(remiss):
    """True om någon faktiskt kan se remissen där den ligger."""
    if remiss.mottagare_person_id:
        return remiss.mottagare_person.is_active
    inkorg = remiss.mottagare_inkorg
    if inkorg.medlemmar.filter(is_active=True).exists():
        return True
    # Ingen medlem, men admin har pekat inkorgen till någon annan
    return inkorg.omdirigera_till is not None and inkorg.omdirigera_till.is_active


def leverera(remiss):
    """Markerar remissen som levererad om någon bevakar mottagaren.

    Används vid nya remisser, vidarebefordran och komplettering.
    Returnerar False om ingen bevakar, då ligger den kvar som SKICKAD.
    """
    if not ar_bevakad(remiss):
        return False
    remiss.status = S.LEVERERAD
    remiss.levererad = timezone.now()
    remiss.save(update_fields=["status", "levererad", "uppdaterad"])
    logga(H.LEVERERAD, None, remiss)  # None = systemet levererade
    return True


def _skapa_och_leverera(avsandare, taggar=(), **falt):
    """Gemensam del för personal- och patientremisser."""
    remiss = Remiss.objects.create(avsandare=avsandare, status=S.SKICKAD, **falt)
    if taggar:
        remiss.taggar.set(taggar)  # många-till-många sätts efter att raden finns
    logga(H.REMISS_SKAPAD, avsandare, remiss)
    leverera(remiss)
    return remiss


# ---------------------------------------------------------------------------
# Åtgärder
# ---------------------------------------------------------------------------

@transaction.atomic
def skicka_remiss(avsandare, patient, mottagare, text="",
                  prioritet=Remiss.Prioritet.NORMAL, taggar=(), avsandare_inkorg=None):
    """Personal skickar en remiss till en person eller en inkorg."""
    if not avsandare.ar_personal:
        raise EjBehorig("Bara personal kan skicka remisser till andra mottagare.")
    if avsandare_inkorg and not avsandare.inkorgar.filter(pk=avsandare_inkorg.pk).exists():
        raise EjBehorig("Du är inte medlem i den inkorg du skickar från.")

    if isinstance(mottagare, Inkorg):
        mottagar_falt = {"mottagare_inkorg": mottagare}
    else:
        mottagar_falt = {"mottagare_person": mottagare}

    return _skapa_och_leverera(
        avsandare,
        taggar=taggar,
        patient=patient,
        text=text,
        prioritet=prioritet,
        avsandare_inkorg=avsandare_inkorg,
        **mottagar_falt,
    )


@transaction.atomic
def skicka_patientremiss(avsandare, verksamhet, text):
    """En patient skickar en remiss. Den hamnar alltid i verksamhetens allmänna inkorg."""
    if not avsandare.ar_patient:
        raise EjBehorig("Kontot är inte kopplat till någon patient.")
    allman = Inkorg.objects.filter(verksamhet=verksamhet, ar_allman=True).first()
    if allman is None:
        raise ValueError(f"{verksamhet} har ingen allmän inkorg.")

    return _skapa_och_leverera(
        avsandare,
        patient=avsandare.patient,
        mottagare_inkorg=allman,
        text=text,
        fran_patient=True,  # inga taggar, normal prioritet
    )

def ar_mottagare(remiss, anvandare):
    """True om användaren är den som ska hantera remissen."""
    if remiss.mottagare_person_id:
        return remiss.mottagare_person_id == anvandare.pk
    inkorg = remiss.mottagare_inkorg
    if inkorg.omdirigera_till_id == anvandare.pk:
        return True
    return inkorg.medlemmar.filter(pk=anvandare.pk).exists()

def ar_avsandare(remiss, anvandare):
    """True om användaren är avsändaren eller med i avsändarens avdelningsinkorg."""
    if remiss.avsandare_id == anvandare.pk:
        return True
    return bool(
        remiss.avsandare_inkorg
        and remiss.avsandare_inkorg.medlemmar.filter(pk=anvandare.pk).exists()
    )

def kan_se(remiss, anvandare):
    """True om användaren får titta på remissen."""
    if ar_mottagare(remiss, anvandare):
        return True
    # Avsändaren och avsändarens avdelning (behövs när komplettering begärs)
    if ar_avsandare(remiss, anvandare):
        return True
    # Kollegor som har blivit taggade på remissen
    if remiss.omnamnanden.filter(till=anvandare).exists():
        return True
    # Patienten remissen gäller
    return remiss.patient.konto_id == anvandare.pk


@transaction.atomic
def oppna(remiss, anvandare):
    """Någon öppnar remissen. Sparar vem/när och loggar varje öppning."""
    if not kan_se(remiss, anvandare):
        raise EjBehorig("Du har inte behörighet att se den här remissen.")

    oppning, ny = Oppning.objects.get_or_create(remiss=remiss, anvandare=anvandare)
    if not ny:
        oppning.save(update_fields=["senast_oppnad"])  # auto_now uppdaterar tiden

    # Bara mottagaren gör en levererad remiss till öppnad
    if remiss.status == S.LEVERERAD and ar_mottagare(remiss, anvandare):
        remiss.status = S.OPPNAD
        remiss.save(update_fields=["status", "uppdaterad"])

    # Taggningar till den här användaren räknas som lästa
    remiss.omnamnanden.filter(till=anvandare, last=False).update(last=True)

    logga(H.OPPNAD, anvandare, remiss)
    return remiss


def _lagg_till_svar(remiss, anvandare, text, typ, ny_status, handelse, atgard):
    """Gemensam del för besvara, avvisa och begar_komplettering.

    Kontrollerar behörighet, status och text, skapar svaret,
    ändrar status och loggar.
    """
    if not ar_mottagare(remiss, anvandare):
        raise EjBehorig("Bara mottagaren kan göra detta med remissen.")
    kontrollera_status(remiss, atgard)
    if not text or not text.strip():
        raise ValueError("Texten får inte vara tom.")

    svar = Svar.objects.create(
        remiss=remiss, typ=typ, text=text.strip(), forfattare=anvandare
    )
    remiss.status = ny_status
    remiss.save(update_fields=["status", "uppdaterad"])
    logga(handelse, anvandare, remiss)
    return svar


@transaction.atomic
def besvara(remiss, anvandare, text):
    """Mottagaren skickar tillbaka en bedömning. Remissen är sedan klar."""
    return _lagg_till_svar(
        remiss, anvandare, text,
        typ=Svar.Typ.BEDOMNING,
        ny_status=S.BESVARAD,
        handelse=H.BESVARAD,
        atgard="besvara",
    )


@transaction.atomic
def avvisa(remiss, anvandare, text):
    """Mottagaren avvisar remissen med en förklaring. Remissen är sedan klar."""
    return _lagg_till_svar(
        remiss, anvandare, text,
        typ=Svar.Typ.AVVISNING,
        ny_status=S.AVVISAD,
        handelse=H.AVVISAD,
        atgard="avvisa",
    )


@transaction.atomic
def begar_komplettering(remiss, anvandare, text):
    """Mottagaren ber avsändaren komplettera remissen.

    Syns för avsändaren och för avsändarens avdelningsinkorg (se kan_se).
    """
    return _lagg_till_svar(
        remiss, anvandare, text,
        typ=Svar.Typ.BEGARAN_KOMPLETTERING,
        ny_status=S.KOMPLETTERING,
        handelse=H.KOMPLETTERING_BEGARD,
        atgard="begar_komplettering",
    )





@transaction.atomic
def komplettera(remiss, anvandare, text):
    """Avsändaren (eller avsändarens avdelning) skickar in kompletteringen.

    Remissen levereras sedan på nytt till mottagaren.
    """
    if not ar_avsandare(remiss, anvandare):
        raise EjBehorig("Bara avsändaren eller avsändarens avdelning kan komplettera.")
    kontrollera_status(remiss, "komplettera")
    if not text or not text.strip():
        raise ValueError("Texten får inte vara tom.")

    svar = Svar.objects.create(
        remiss=remiss, typ=Svar.Typ.KOMPLETTERING, text=text.strip(), forfattare=anvandare
    )
    remiss.status = S.SKICKAD
    remiss.save(update_fields=["status", "uppdaterad"])
    logga(H.KOMPLETTERAD, anvandare, remiss)
    leverera(remiss)  # tillbaka till LEVERERAD om någon bevakar mottagaren
    return svar

@transaction.atomic
def vidarebefordra(remiss, anvandare, ny_mottagare, meddelande=""):
    """Mottagaren skickar remissen vidare till en annan person eller inkorg.

    Remissen byter mottagare, blir SKICKAD och levereras på nytt.
    Varifrån, vart, av vem och varför sparas i Vidarebefordran.
    """
    if not ar_mottagare(remiss, anvandare):
        raise EjBehorig("Bara mottagaren kan vidarebefordra remissen.")
    kontrollera_status(remiss, "vidarebefordra")

    if isinstance(ny_mottagare, Inkorg):
        till_person, till_inkorg = None, ny_mottagare
    else:
        if not ny_mottagare.ar_personal or not ny_mottagare.is_active:
            raise ValueError("Remissen kan bara vidarebefordras till aktiv personal.")
        till_person, till_inkorg = ny_mottagare, None

    if (till_person and till_person.pk == remiss.mottagare_person_id) or (
        till_inkorg and till_inkorg.pk == remiss.mottagare_inkorg_id
    ):
        raise ValueError("Remissen ligger redan hos den mottagaren.")

    flytt = Vidarebefordran.objects.create(
        remiss=remiss,
        utford_av=anvandare,
        fran_person=remiss.mottagare_person,
        fran_inkorg=remiss.mottagare_inkorg,
        till_person=till_person,
        till_inkorg=till_inkorg,
        meddelande=meddelande.strip(),
    )
    # Loggas innan bytet, så att raden hamnar hos den gamla verksamheten.
    # Den nya verksamheten får sin LEVERERAD-rad från leverera() nedan.
    logga(H.VIDAREBEFORDRAD, anvandare, remiss, beskrivning=str(flytt))

    remiss.mottagare_person = till_person
    remiss.mottagare_inkorg = till_inkorg
    remiss.status = S.SKICKAD
    remiss.save(update_fields=["mottagare_person", "mottagare_inkorg", "status", "uppdaterad"])
    leverera(remiss)
    return flytt

@transaction.atomic
def omnamn(remiss, anvandare, kollega, meddelande=""):
    """Personal taggar en kollega på remissen, t.ex. "Detta är din patient".

    Remissen flyttas inte och status ändras inte. Kollegan får en notis
    och kan sedan se remissen (se kan_se).
    """
    if not anvandare.ar_personal or not kan_se(remiss, anvandare):
        raise EjBehorig("Du kan bara tagga kollegor på remisser du själv kan se.")
    if not kollega.ar_personal or not kollega.is_active:
        raise ValueError("Du kan bara tagga aktiv personal.")
    if kollega.pk == anvandare.pk:
        raise ValueError("Du kan inte tagga dig själv.")

    omnamnande = Omnamnande.objects.create(
        remiss=remiss, fran=anvandare, till=kollega, meddelande=meddelande.strip()
    )
    logga(H.OMNAMND, anvandare, remiss, beskrivning=str(omnamnande))
    return omnamnande