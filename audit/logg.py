"""Ett enda sätt att skriva till aktivitetsloggen, för hela systemet.

Alla appar (remisser, inloggning, admin, journaler) loggar via logga()
i stället för att skapa Aktivitet-rader själva.
"""

from .models import Aktivitet

E = Aktivitet.Entitetstyp
H = Aktivitet.Handelse

# Modellens klassnamn -> entitetstyp i loggen
_ENTITETSTYPER = {
    "Remiss": E.REMISS,
    "User": E.ANVANDARE,
    "Grupp": E.GRUPP,
    "Organisation": E.ORGANISATION,
    "Patient": E.PATIENT,
    "Remissmall": E.REMISSMALL,
    "Tagg": E.TAGG,
}

_INLOGGNINGAR = {H.INLOGGNING, H.INLOGGNING_MISSLYCKAD, H.UTLOGGNING}


def logga(handelse, anvandare=None, remiss=None, beskrivning="",
          organisation=None, grupp=None, entitet=None):
    """Skriver en rad i aktivitetsloggen och returnerar den.

    handelse:     ett värde från Aktivitet.Handelse, t.ex. Aktivitet.Handelse.OPPNAD
    anvandare:    vem som gjorde det. None = systemet (t.ex. automatisk leverans)
    remiss:       remissen det gäller, eller None (t.ex. vid inloggning)
    beskrivning:  kort text för admin. Skriv inga journaluppgifter här.
    organisation: vilken organisations logg raden hör till. Utelämnas den räknas
                  den ut: remissens mottagande organisation, annars användarens.
    grupp:        gruppen raden gäller. Utelämnas den tas remissens mottagande grupp.
    entitet:      saken raden gäller om det inte är en remiss, t.ex. en User
                  eller Grupp som admin ändrade. Styr entitetstyp och entitet_id.
    """
    if remiss is not None:
        entitet = remiss
        if grupp is None:
            grupp = remiss.mottagare_grupp
    elif entitet is not None and type(entitet).__name__ == "Grupp" and grupp is None:
        grupp = entitet

    if entitet is not None:
        entitetstyp = _ENTITETSTYPER.get(type(entitet).__name__, E.OVRIGT)
        entitet_id = str(entitet.pk or "")
    elif handelse in _INLOGGNINGAR:
        entitetstyp, entitet_id = E.INLOGGNING, ""
    else:
        entitetstyp, entitet_id = E.OVRIGT, ""

    if organisation is None:
        if remiss is not None and remiss.mottagande_organisation is not None:
            organisation = remiss.mottagande_organisation
        elif grupp is not None:
            organisation = grupp.organisation
        elif anvandare is not None:
            organisation = anvandare.organisation

    return Aktivitet.objects.create(
        handelse=handelse,
        anvandare=anvandare,
        remiss=remiss,
        grupp=grupp,
        organisation=organisation,
        entitetstyp=entitetstyp,
        entitet_id=entitet_id,
        beskrivning=beskrivning,
    )
