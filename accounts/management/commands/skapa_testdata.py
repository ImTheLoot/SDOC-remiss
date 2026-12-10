"""Skapar testanvändare så att man kan logga in och prova systemet.

Kör:
    python manage.py skapa_testdata

Går att köra flera gånger: det som redan finns skapas inte igen.
Bara påhittade uppgifter, och bara när DEBUG är på (aldrig i produktion).

Alla loggar in på /login/ med personnummer. Lösenordet är LOSENORD nedan,
utom för IT-admin som har lösenordet "admin":

    Roll                 Namn                      Personnummer
    -------------------  ------------------------  -------------
    IT-admin             IT Admin                  00000000-0000
    Organisationsadmin   Olle Organisationsadmin   19700101-1234
    Läkare               Lisa Läkare               19900101-1234
    Patient              Pelle Patient             19800101-1111
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import Grupp, Organisation, User
from referrals.models import Patient

LOSENORD = "test1234"

ORGANISATION = "Ögonkliniken"

# Grupper i organisationen. "Allmän" tar emot patienternas egna remisser.
GRUPPER = [
    {"namn": "Allmän", "ar_allman": True},
    {"namn": "Retina", "ar_allman": False},
]

ANVANDARE = [
    {
        "roll": "IT-admin",
        "personnummer": "00000000-0000",
        "losenord": "admin",
        "first_name": "IT",
        "last_name": "Admin",
        "is_staff": True,
        "is_superuser": True,  # superuser: ser allt, även /admin/
        "utan_organisation": True,  # IT hör inte till någon vårdorganisation
    },
    {
        "roll": "Organisationsadmin",
        "personnummer": "19700101-1234",
        "first_name": "Olle",
        "last_name": "Organisationsadmin",
        "yrkesroll": User.Yrkesroll.LAKARE,
        "ar_organisationsadmin": True,
        "is_staff": True,  # så att aktivitetsloggen även syns i /admin/
        "grupper": ["Allmän", "Retina"],
    },
    {
        "roll": "Läkare",
        "personnummer": "19900101-1234",
        "first_name": "Lisa",
        "last_name": "Läkare",
        "yrkesroll": User.Yrkesroll.LAKARE,
        "grupper": ["Allmän", "Retina"],
    },
    {
        "roll": "Patient",
        "personnummer": "19800101-1111",
        "first_name": "Pelle",
        "last_name": "Patient",
        "patient": True,  # kopplas till en Patient-rad, ingen yrkesroll
    },
]


class Command(BaseCommand):
    help = "Skapar testanvändare (IT-admin, organisationsadmin, läkare och patient) för lokal testning."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Testdata skapas bara när DEBUG är på.")

        org, _ = Organisation.objects.get_or_create(namn=ORGANISATION)
        grupper = {}
        for g in GRUPPER:
            grupp, _ = Grupp.objects.get_or_create(
                organisation=org, namn=g["namn"], defaults={"ar_allman": g["ar_allman"]}
            )
            grupper[g["namn"]] = grupp

        for uppgifter in ANVANDARE:
            self._skapa(dict(uppgifter), org, grupper)

        self.stdout.write("")
        self.stdout.write(f"Logga in på /login/ med lösenordet: {LOSENORD} (IT-admin: admin)")

    def _skapa(self, u, org, grupper):
        roll = u.pop("roll")
        pnr = u.pop("personnummer")
        gruppnamn = u.pop("grupper", [])
        ar_patient = u.pop("patient", False)
        losenord = u.pop("losenord", LOSENORD)
        utan_organisation = u.pop("utan_organisation", False)

        anvandare = User.objects.filter(personnummer=pnr).first()
        if anvandare:
            self.stdout.write(f"Fanns redan:  {roll:<20} {anvandare}  ({pnr})")
        else:
            if not ar_patient and not utan_organisation:
                u["organisation"] = org
            anvandare = User.objects.create_user(pnr, losenord, **u)
            self.stdout.write(self.style.SUCCESS(f"Skapad:       {roll:<20} {anvandare}  ({pnr})"))

        for namn in gruppnamn:
            grupper[namn].medlemmar.add(anvandare)

        if ar_patient:
            Patient.objects.get_or_create(
                personnummer=pnr,
                defaults={
                    "fornamn": anvandare.first_name,
                    "efternamn": anvandare.last_name,
                    "konto": anvandare,
                },
            )
