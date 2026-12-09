"""Det man kan göra med en remiss: spara utkast, skicka, öppna, tilldela, svara osv.

Varje åtgärd är en funktion här. Vyer och API anropar dessa funktioner
i stället för att ändra Remiss direkt, så att regler och aktivitetslogg
alltid följs.

Remisser skickas alltid till en grupp (Grupp). Inom gruppen kan någon
tilldelas som handläggare, och mottagaren sätter prioritet (Prio 1-3).
"""

from django.db import transaction
from django.utils import timezone

from accounts.models import Grupp
from audit.logg import logga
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
    "uppdatera_utkast": {S.UTKAST},
    "skicka_utkast": {S.UTKAST},
    "satt_pa_vantelista": {S.OPPNAD},
    "besvara": {S.OPPNAD, S.VANTELISTA},
    "avvisa": {S.OPPNAD, S.VANTELISTA},
    "begar_komplettering": {S.OPPNAD, S.VANTELISTA},
    "komplettera": {S.KOMPLETTERING},
    "vidarebefordra": {S.OPPNAD, S.VANTELISTA},
    "satt_prioritet": {S.LEVERERAD, S.OPPNAD, S.KOMPLETTERING, S.VANTELISTA},
    "tilldela": {S.LEVERERAD, S.OPPNAD, S.KOMPLETTERING, S.VANTELISTA},
}

# Fält i ett utkast som avsändaren får fylla i och ändra
UTKASTFALT = {
    "mottagare_grupp", "avsandare_grupp", "remisstyp", "anledning",
    "symtombeskrivning", "mall", "mall_data",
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

def ar_bevakad(remiss):
    """True om någon faktiskt kan se remissen i gruppens remisskorg."""
    grupp = remiss.mottagare_grupp
    if grupp.medlemmar.filter(is_active=True).exists():
        return True
    # Ingen medlem, men admin har pekat gruppen till någon annan
    return grupp.omdirigera_till is not None and grupp.omdirigera_till.is_active


def leverera(remiss):
    """Markerar remissen som levererad om någon bevakar gruppen.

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


def _kontrollera_avsandare(avsandare, avsandare_grupp):
    if not avsandare.ar_personal:
        raise EjBehorig("Bara personal kan skapa remisser.")
    if avsandare_grupp and not avsandare.grupper.filter(pk=avsandare_grupp.pk).exists():
        raise EjBehorig("Du är inte medlem i den grupp du skickar från.")


def _kontrollera_mottagare(remiss):
    """Det som måste stämma innan en remiss skickas."""
    grupp = remiss.mottagare_grupp
    if grupp is None:
        raise ValueError("Välj en mottagande grupp innan remissen skickas.")
    if not grupp.ar_aktiv:
        raise ValueError(f"Gruppen {grupp} är inaktiverad och tar inte emot remisser.")
    if remiss.mall_id:
        mall = remiss.mall
        if mall.organisation_id != grupp.organisation_id:
            raise ValueError("Mallen hör inte till den mottagande organisationen.")
        if not mall.ar_aktiv:
            raise ValueError("Mallen är inaktiverad.")


def _skicka(remiss, avsandare):
    """Gemensamt för alla sätt att skicka: status, tid, logg och leverans."""
    remiss.status = S.SKICKAD
    remiss.skickad = timezone.now()
    remiss.save()
    logga(H.REMISS_SKICKAD, avsandare, remiss)
    leverera(remiss)
    return remiss


# ---------------------------------------------------------------------------
# Utkast och skicka (avsändarens sida)
# ---------------------------------------------------------------------------

@transaction.atomic
def spara_utkast(avsandare, patient, taggar=(), **falt):
    """Sparar en ny remiss som utkast. Ingen mottagare ser den än.

    falt: mottagare_grupp, avsandare_grupp, remisstyp, anledning,
          symtombeskrivning, mall, mall_data. Allt får vara tomt.
    """
    okanda = set(falt) - UTKASTFALT
    if okanda:
        raise ValueError(f"Okända fält: {', '.join(sorted(okanda))}")
    _kontrollera_avsandare(avsandare, falt.get("avsandare_grupp"))

    remiss = Remiss.objects.create(
        avsandare=avsandare, patient=patient, status=S.UTKAST, **falt
    )
    if taggar:
        remiss.taggar.set(taggar)
    logga(H.UTKAST_SPARAT, avsandare, remiss)
    return remiss


@transaction.atomic
def uppdatera_utkast(remiss, anvandare, taggar=None, **falt):
    """Avsändaren ändrar i sitt utkast."""
    if remiss.avsandare_id != anvandare.pk:
        raise EjBehorig("Bara den som skapade utkastet kan ändra det.")
    kontrollera_status(remiss, "uppdatera_utkast")
    okanda = set(falt) - UTKASTFALT - {"patient"}
    if okanda:
        raise ValueError(f"Okända fält: {', '.join(sorted(okanda))}")
    if "avsandare_grupp" in falt:
        _kontrollera_avsandare(anvandare, falt["avsandare_grupp"])

    for namn, varde in falt.items():
        setattr(remiss, namn, varde)
    remiss.save()
    if taggar is not None:
        remiss.taggar.set(taggar)
    logga(H.UTKAST_SPARAT, anvandare, remiss)
    return remiss


@transaction.atomic
def skicka_utkast(remiss, anvandare):
    """Avsändaren skickar ett sparat utkast till den valda gruppen."""
    if remiss.avsandare_id != anvandare.pk:
        raise EjBehorig("Bara den som skapade utkastet kan skicka det.")
    kontrollera_status(remiss, "skicka_utkast")
    _kontrollera_mottagare(remiss)
    return _skicka(remiss, anvandare)


@transaction.atomic
def skicka_remiss(avsandare, patient, mottagare_grupp, taggar=(), **falt):
    """Personal skapar och skickar en remiss direkt, utan att spara utkast först.

    falt: avsandare_grupp, remisstyp, anledning, symtombeskrivning, mall, mall_data.
    """
    okanda = set(falt) - UTKASTFALT
    if okanda:
        raise ValueError(f"Okända fält: {', '.join(sorted(okanda))}")
    _kontrollera_avsandare(avsandare, falt.get("avsandare_grupp"))

    remiss = Remiss(
        avsandare=avsandare, patient=patient, mottagare_grupp=mottagare_grupp,
        status=S.UTKAST, **falt
    )
    _kontrollera_mottagare(remiss)
    remiss.save()
    if taggar:
        remiss.taggar.set(taggar)
    return _skicka(remiss, avsandare)


@transaction.atomic
def skicka_patientremiss(avsandare, organisation, symtombeskrivning, anledning=""):
    """En patient skickar en remiss. Den hamnar alltid i organisationens allmänna grupp."""
    if not avsandare.ar_patient:
        raise EjBehorig("Kontot är inte kopplat till någon patient.")
    allman = Grupp.objects.filter(
        organisation=organisation, ar_allman=True, ar_aktiv=True
    ).first()
    if allman is None:
        raise ValueError(f"{organisation} har ingen allmän grupp.")

    remiss = Remiss.objects.create(
        avsandare=avsandare,
        patient=avsandare.patient,
        mottagare_grupp=allman,
        symtombeskrivning=symtombeskrivning,
        anledning=anledning,
        fran_patient=True,
        status=S.UTKAST,
    )
    return _skicka(remiss, avsandare)


# ---------------------------------------------------------------------------
# Vem får göra vad
# ---------------------------------------------------------------------------

def ar_mottagare(remiss, anvandare):
    """True om användaren hanterar remissen: medlem i gruppen,
    gruppen är omdirigerad till hen, eller hen är handläggare."""
    if remiss.status == S.UTKAST or remiss.mottagare_grupp_id is None:
        return False
    if remiss.handlaggare_id == anvandare.pk:
        return True
    grupp = remiss.mottagare_grupp
    if grupp.omdirigera_till_id == anvandare.pk:
        return True
    return grupp.medlemmar.filter(pk=anvandare.pk).exists()


def ar_avsandare(remiss, anvandare):
    """True om användaren är avsändaren eller med i avsändarens grupp."""
    if remiss.avsandare_id == anvandare.pk:
        return True
    return bool(
        remiss.avsandare_grupp
        and remiss.avsandare_grupp.medlemmar.filter(pk=anvandare.pk).exists()
    )


def kan_se(remiss, anvandare):
    """True om användaren får titta på remissen."""
    if remiss.status == S.UTKAST:
        return remiss.avsandare_id == anvandare.pk  # utkast är privata
    if ar_mottagare(remiss, anvandare):
        return True
    # Avsändaren och avsändarens grupp (behövs när komplettering begärs)
    if ar_avsandare(remiss, anvandare):
        return True
    # Kollegor som har blivit taggade på remissen
    if remiss.omnamnanden.filter(till=anvandare).exists():
        return True
    # Patienten remissen gäller
    return remiss.patient.konto_id == anvandare.pk


def _kontrollera_mottagare_atgard(remiss, anvandare, atgard):
    if not ar_mottagare(remiss, anvandare):
        raise EjBehorig("Bara den mottagande gruppen kan göra detta med remissen.")
    kontrollera_status(remiss, atgard)


# ---------------------------------------------------------------------------
# Mottagarens åtgärder
# ---------------------------------------------------------------------------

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


@transaction.atomic
def tilldela(remiss, anvandare, handlaggare):
    """Sätter vem i gruppen som handlägger remissen. None = otilldelad.

    "Ta ärendet" är tilldela(remiss, jag, jag).
    """
    _kontrollera_mottagare_atgard(remiss, anvandare, "tilldela")
    if handlaggare is not None:
        if not handlaggare.is_active:
            raise ValueError("Handläggaren måste vara ett aktivt konto.")
        if not remiss.mottagare_grupp.medlemmar.filter(pk=handlaggare.pk).exists():
            raise ValueError("Handläggaren måste vara medlem i den mottagande gruppen.")

    remiss.handlaggare = handlaggare
    remiss.save(update_fields=["handlaggare", "uppdaterad"])
    text = f"Handläggare: {handlaggare}" if handlaggare else "Handläggare borttagen"
    logga(H.TILLDELAD, anvandare, remiss, beskrivning=text)
    return remiss


@transaction.atomic
def satt_prioritet(remiss, anvandare, prioritet):
    """Mottagaren sätter Prio 1, 2 eller 3. Tom sträng = Saknar prio."""
    _kontrollera_mottagare_atgard(remiss, anvandare, "satt_prioritet")
    if prioritet not in Remiss.Prioritet.values and prioritet != "":
        raise ValueError(f"Okänd prioritet: {prioritet!r}")

    remiss.prioritet = prioritet
    remiss.save(update_fields=["prioritet", "uppdaterad"])
    logga(H.PRIORITET_SATT, anvandare, remiss, beskrivning=remiss.prioritet_text)
    return remiss


@transaction.atomic
def satt_pa_vantelista(remiss, anvandare, meddelande=""):
    """Mottagaren har bedömt remissen och lägger patienten på väntelistan.

    Remissen besvaras sedan som vanligt när patienten har setts.
    """
    _kontrollera_mottagare_atgard(remiss, anvandare, "satt_pa_vantelista")
    remiss.status = S.VANTELISTA
    remiss.save(update_fields=["status", "uppdaterad"])
    logga(H.VANTELISTA, anvandare, remiss, beskrivning=meddelande.strip())
    return remiss


def _lagg_till_svar(remiss, anvandare, text, typ, ny_status, handelse, atgard):
    """Gemensam del för besvara, avvisa och begar_komplettering.

    Kontrollerar behörighet, status och text, skapar svaret,
    ändrar status och loggar.
    """
    _kontrollera_mottagare_atgard(remiss, anvandare, atgard)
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

    Syns för avsändaren och för avsändarens grupp (se kan_se).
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
    """Avsändaren (eller avsändarens grupp) skickar in kompletteringen.

    Remissen levereras sedan på nytt till gruppen.
    """
    if not ar_avsandare(remiss, anvandare):
        raise EjBehorig("Bara avsändaren eller avsändarens grupp kan komplettera.")
    kontrollera_status(remiss, "komplettera")
    if not text or not text.strip():
        raise ValueError("Texten får inte vara tom.")

    svar = Svar.objects.create(
        remiss=remiss, typ=Svar.Typ.KOMPLETTERING, text=text.strip(), forfattare=anvandare
    )
    remiss.status = S.SKICKAD
    remiss.save(update_fields=["status", "uppdaterad"])
    logga(H.KOMPLETTERAD, anvandare, remiss)
    leverera(remiss)  # tillbaka till LEVERERAD om någon bevakar gruppen
    return svar


@transaction.atomic
def vidarebefordra(remiss, anvandare, ny_grupp, meddelande=""):
    """Mottagaren skickar remissen vidare till en annan grupp.

    Remissen byter grupp, blir otilldelad och SKICKAD, och levereras på nytt.
    Varifrån, vart, av vem och varför sparas i Vidarebefordran.
    """
    _kontrollera_mottagare_atgard(remiss, anvandare, "vidarebefordra")
    if not ny_grupp.ar_aktiv:
        raise ValueError(f"Gruppen {ny_grupp} är inaktiverad.")
    if ny_grupp.pk == remiss.mottagare_grupp_id:
        raise ValueError("Remissen ligger redan i den gruppen.")

    flytt = Vidarebefordran.objects.create(
        remiss=remiss,
        utford_av=anvandare,
        fran_grupp=remiss.mottagare_grupp,
        till_grupp=ny_grupp,
        meddelande=meddelande.strip(),
    )
    # Loggas innan bytet, så att raden hamnar hos den gamla organisationen.
    # Den nya får sin LEVERERAD-rad från leverera() nedan.
    logga(H.VIDAREBEFORDRAD, anvandare, remiss, beskrivning=str(flytt))

    remiss.mottagare_grupp = ny_grupp
    remiss.handlaggare = None  # den nya gruppen bestämmer själv vem som tar den
    remiss.status = S.SKICKAD
    remiss.save(update_fields=["mottagare_grupp", "handlaggare", "status", "uppdaterad"])
    leverera(remiss)
    return flytt


@transaction.atomic
def omnamn(remiss, anvandare, kollega, meddelande=""):
    """Personal taggar en kollega på remissen, t.ex. "Detta är din patient".

    Remissen flyttas inte och status ändras inte. Kollegan får en notis
    och kan sedan se remissen (se kan_se).
    """
    if remiss.status == S.UTKAST:
        raise OgiltigStatus("Man kan inte tagga kollegor på ett utkast.")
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
