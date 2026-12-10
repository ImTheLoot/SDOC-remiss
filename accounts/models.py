from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models

from .personnummer import normalisera


class Organisation(models.Model):
    """En vårdgivare, t.ex. en ögonklinik eller en vårdcentral."""

    namn = models.CharField(max_length=200)

    class Meta:
        verbose_name = "organisation"
        verbose_name_plural = "organisationer"
        ordering = ["namn"]

    def __str__(self):
        return self.namn


class UserManager(BaseUserManager):
    """Hanterar skapandet av användare som loggar in med personnummer."""

    def create_user(self, personnummer, password=None, **extra):
        if not personnummer:
            raise ValueError("Personnummer krävs")
        personnummer = normalisera(personnummer)  # kastar ValidationError om fel
        user = self.model(personnummer=personnummer, **extra)
        user.set_password(password)  # sparar lösenordet hashat
        user.save(using=self._db) # sparar användaren i databasen
        return user

    def create_superuser(self, personnummer, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(personnummer, password, **extra)

    def get_by_natural_key(self, personnummer):
        """Används vid inloggning: går att logga in med eller utan bindestreck."""
        try:
            personnummer = normalisera(personnummer)
        except ValidationError:
            pass  # hittas inte, och inloggningen misslyckas som vanligt
        return super().get_by_natural_key(personnummer)


class User(AbstractUser):
    """Alla som kan logga in: personal, organisationsadmins och patienter."""

    class Yrkesroll(models.TextChoices):
        EJ_ANGIVEN = "ej_angiven", "Ej angiven"
        LAKARE = "lakare", "Läkare"
        SJUKSKOTERSKA = "sjukskoterska", "Sjuksköterska"
        DISTRIKTSSKOTERSKA = "distriktsskoterska", "Distriktssköterska"
        DISTRIKTSLAKARE = "distriktslakare", "Distriktsläkare"

    username = None  # ta bort Djangos vanliga användarnamn
    personnummer = models.CharField(max_length=13, unique=True)  # ÅÅÅÅMMDD-XXXX
    # Tomt = ingen personal (t.ex. ett patientkonto).
    # "Ej angiven" = personal som ännu inte fått en yrkesroll.
    yrkesroll = models.CharField(max_length=30, choices=Yrkesroll.choices, blank=True)
    organisation = models.ForeignKey(
        Organisation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="anvandare",
    )
    # Organisationsadmin (t.ex. överläkare): hanterar användare, grupper och
    # mallar i sin egen organisation. Inte samma sak som is_superuser (IT).
    ar_organisationsadmin = models.BooleanField(default=False)

    USERNAME_FIELD = "personnummer"  # detta loggar man in med
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        verbose_name = "användare"
        verbose_name_plural = "användare"

    def __str__(self):
        return self.get_full_name() or self.personnummer

    @property
    def ar_personal(self):
        """True om användaren jobbar i vården (har en yrkesroll, även "Ej angiven")."""
        return bool(self.yrkesroll)

    @property
    def ar_patient(self):
        """True om användaren har en kopplad patientrad (Patient.konto)."""
        return hasattr(self, "patient")


class Grupp(models.Model):
    """En specialistgrupp i en organisation, t.ex. "Retina" eller "Läkare".

    Remisser skickas alltid till en grupp, och gruppens remisskorg visar dem.
    Inom gruppen kan en remiss tilldelas en handläggare (Remiss.handlaggare).
    En användare kan vara med i flera grupper.
    """

    namn = models.CharField(max_length=200)
    organisation = models.ForeignKey(
        Organisation,
        on_delete=models.CASCADE,
        related_name="grupper",
    )
    medlemmar = models.ManyToManyField(
        User,
        blank=True,
        related_name="grupper",  # user.grupper.all() = mina grupper
    )
    beskrivning = models.TextField(blank=True)
    ar_allman = models.BooleanField(default=False)  # dit patienternas remisser hamnar
    ar_aktiv = models.BooleanField(default=True)  # inaktiv = går inte att skicka till
    omdirigera_till = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="omdirigerade_grupper",  # när ingen bevakar gruppen
    )

    class Meta:
        verbose_name = "grupp"
        verbose_name_plural = "grupper"
        ordering = ["organisation", "namn"]

    def __str__(self):
        return f"{self.namn} ({self.organisation})"
