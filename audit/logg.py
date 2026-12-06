"""Ett enda sätt att skriva till aktivitetsloggen, för hela systemet.

Alla appar (remisser, inloggning, admin, journaler) loggar via logga()
i stället för att skapa Aktivitet-rader själva.
"""

from .models import Aktivitet


def logga(handelse, anvandare=None, remiss=None, beskrivning="", verksamhet=None):
    """Skriver en rad i aktivitetsloggen och returnerar den.

    handelse:    ett värde från Aktivitet.Handelse, t.ex. Aktivitet.Handelse.OPPNAD
    anvandare:   vem som gjorde det. None = systemet (t.ex. automatisk leverans)
    remiss:      remissen det gäller, eller None (t.ex. vid inloggning)
    beskrivning: kort text för admin. Skriv inga journaluppgifter här.
    verksamhet:  vilken verksamhets logg raden hör till. Utelämnas den räknas
                 den ut: remissens mottagande verksamhet, annars användarens.
    """
    if verksamhet is None:
        if remiss is not None:
            verksamhet = remiss.mottagande_verksamhet
        elif anvandare is not None:
            verksamhet = anvandare.verksamhet

    return Aktivitet.objects.create(
        handelse=handelse,
        anvandare=anvandare,
        remiss=remiss,
        verksamhet=verksamhet,
        beskrivning=beskrivning,
    )
