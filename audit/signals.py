"""Loggar inloggningar automatiskt.

Django skickar en signal varje gång någon loggar in eller misslyckas.
Funktionerna här tar emot signalerna och skriver till aktivitetsloggen.
Det fungerar för alla sätt att logga in: admin, egna inloggningssidor
och senare BankID.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .logg import logga
from .models import Aktivitet

H = Aktivitet.Handelse


def _ip(request):
    """IP-adressen anropet kom från, om den finns."""
    if request is None:
        return ""
    return request.META.get("REMOTE_ADDR", "")


@receiver(user_logged_in)
def logga_inloggning(sender, request, user, **kwargs):
    logga(H.INLOGGNING, user, beskrivning=f"IP {_ip(request)}".strip())


@receiver(user_login_failed)
def logga_misslyckad_inloggning(sender, credentials, request=None, **kwargs):
    # credentials innehåller det som skrevs in. Lösenordet är redan
    # bortmaskat av Django, och vi sparar det aldrig.
    User = get_user_model()
    personnummer = credentials.get(User.USERNAME_FIELD)
    anvandare = User.objects.filter(personnummer=personnummer).first()
    # Finns kontot kopplas raden till det. Finns det inte sparas inget
    # personnummer, eftersom det kan vara någon annans.
    logga(
        H.INLOGGNING_MISSLYCKAD,
        anvandare,
        beskrivning=f"IP {_ip(request)}".strip(),
    )