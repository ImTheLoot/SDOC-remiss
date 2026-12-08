from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models


class Verksamhet(models.Model):
    """En vårdverksamhet, t.ex. en ögonklinik eller en vårdcentral."""

    namn = models.CharField(max_length=200)

    class Meta:
        verbose_name = "verksamhet"
        verbose_name_plural = "verksamheter"
        ordering = ["namn"]

    def __str__(self):
        return self.namn


class UserManager(BaseUserManager):
    """Hanterar skapandet av användare som loggar in med personnummer."""

    def create_user(self, personnummer, password=None, **extra):
        if not personnummer:
            raise ValueError("Personnummer krävs")
        if len(personnummer) != 12 or not personnummer.isdigit():
            raise ValueError("Personnumret måste vara 12 siffror (ÅÅÅÅMMDDXXXX)")
        user = self.model(personnummer=personnummer, **extra)
        user.set_password(password)  # sparar lösenordet hashat
        user.save(using=self._db) # sparar användaren i databasen
        return user

    def create_superuser(self, personnummer, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(personnummer, password, **extra)


class User(AbstractUser):
    """Alla som kan logga in: personal, admins och patienter."""

    class Yrkesroll(models.TextChoices):
        LAKARE = "lakare", "Läkare"
        SJUKSKOTERSKA = "sjukskoterska", "Sjuksköterska"
        DISTRIKTSLAKARE = "distriktslakare", "Distriktsläkare"

    username = None  # ta bort Djangos vanliga användarnamn
    personnummer = models.CharField(max_length=12, unique=True)  # ÅÅÅÅMMDDXXXX
    yrkesroll = models.CharField(
        max_length=30, choices=Yrkesroll.choices, blank=True  # tomt = ingen personal
    )
    verksamhet = models.ForeignKey(
        Verksamhet,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="anvandare",
    )
    # Verksamhetsadmin (t.ex. överläkare): hanterar användare, grupper och mallar
    # i sin egen verksamhet. Inte samma sak som is_superuser (IT/systemadmin).
    ar_verksamhetsadmin = models.BooleanField(default=False)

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
        """True om användaren jobbar i vården (har en yrkesroll)."""
        return bool(self.yrkesroll)

    @property
    def ar_patient(self):
        """True om användaren har en kopplad patientrad.

        Kräver att Patient.konto får related_name="patient" när Patient-modellen skrivs.
        """
        return hasattr(self, "patient")


class Inkorg(models.Model):
    """En delad inkorg, t.ex. en subspecialitet ("Retina") eller en avdelning.

    Medlemmarna ser alla remisser som skickas hit. En användare kan vara med
    i flera inkorgar (som roller på Discord). Den personliga inkorgen är ingen
    rad här, den är bara remisser där mottagare_person är användaren.
    """

    namn = models.CharField(max_length=200)
    verksamhet = models.ForeignKey(
        Verksamhet,
        on_delete=models.CASCADE,
        related_name="inkorgar",
    )
    medlemmar = models.ManyToManyField(
        User,
        blank=True,
        related_name="inkorgar",  # user.inkorgar.all() = mina delade inkorgar
    )
    beskrivning = models.TextField(blank=True)
    ar_allman = models.BooleanField(default=False)  # dit patienternas remisser hamnar
    omdirigera_till = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="omdirigerade_inkorgar",  # när ingen bevakar inkorgen
    )

    class Meta:
        verbose_name = "inkorg"
        verbose_name_plural = "inkorgar"
        ordering = ["verksamhet", "namn"]

    def __str__(self):
        return f"{self.namn} ({self.verksamhet})"
