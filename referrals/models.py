from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from accounts.personnummer import fodelsedatum, normalisera


class Remisstyp(models.TextChoices):
    """Vilken sorts remiss det är. Fler typer läggs till här."""

    NYBESOK = "nybesok", "Nybesök"


class Patient(models.Model):
    """
    En patients uppgifter i vården.

    Inte samma sak som inloggningskontot: alla patienter loggar inte in,
    och en läkare kan också vara patient. Kopplingen görs via 'konto'.

    Födelsedatum räknas ut från personnumret när patienten sparas.
    """
    personnummer = models.CharField(max_length=13, unique=True)  # ÅÅÅÅMMDD-XXXX
    fornamn = models.CharField(max_length=100)
    efternamn = models.CharField(max_length=100)
    fodelsedatum = models.DateField(editable=False)  # sätts av save()
    telefon = models.CharField(max_length=20, blank=True)
    epost = models.EmailField(blank=True)
    adress = models.CharField(max_length=300, blank=True)
    konto = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="patient",  # används av user.ar_patient i accounts
    )

    class Meta:
        verbose_name = "patient"
        verbose_name_plural = "patienter"
        ordering = ["efternamn", "fornamn"]

    def __str__(self):
        return f"{self.fornamn} {self.efternamn} ({self.personnummer})"

    def clean(self):
        # Körs av formulär (t.ex. admin), så att felet visas vid fältet
        try:
            self.personnummer = normalisera(self.personnummer)
            self.fodelsedatum = fodelsedatum(self.personnummer)
        except ValidationError as fel:
            raise ValidationError({"personnummer": fel.messages})

    def save(self, *args, **kwargs):
        # Även när kod sparar direkt, utan formulär
        self.personnummer = normalisera(self.personnummer)
        self.fodelsedatum = fodelsedatum(self.personnummer)
        super().save(*args, **kwargs)


class Tagg(models.Model):
    """
    En kategori som admin skapar för sin organisation, t.ex. en sjukdom eller
    ett tillstånd som "Katarakt" eller "Diabetes".
    """
    organisation = models.ForeignKey(
        "accounts.Organisation",
        on_delete=models.CASCADE,
        related_name="taggar",
    )
    namn = models.CharField(max_length=100)
    farg = models.CharField(max_length=7, default="#888888")  # hex-färg, t.ex. "#3b82f6"

    class Meta:
        verbose_name = "tagg"
        verbose_name_plural = "taggar"
        ordering = ["namn"]
        unique_together = ["organisation", "namn"]  # samma namn bara en gång per organisation

    def __str__(self):
        return self.namn


class Remissmall(models.Model):
    """En förifylld mall som avsändare väljer när de skickar till organisationen.

    Organisationsadmin bygger mallarna. Mallens frågor ("strukturerade fält")
    ligger i 'falt' som en lista, t.ex.:
        [{"namn": "rokare", "etikett": "Rökare?", "typ": "val", "alternativ": ["Ja", "Nej"]},
         {"namn": "allergier", "etikett": "Allergier", "typ": "text"}]
    Svaren sparas på remissen i Remiss.mall_data, med samma 'namn' som nycklar.
    """

    organisation = models.ForeignKey(
        "accounts.Organisation",
        on_delete=models.PROTECT,  # en organisation med mallar kan inte raderas
        related_name="remissmallar",
    )
    namn = models.CharField(max_length=200)
    remisstyp = models.CharField(
        max_length=20, choices=Remisstyp.choices, default=Remisstyp.NYBESOK
    )
    beskrivning = models.TextField(blank=True)
    falt = models.JSONField(default=list, blank=True)
    ar_aktiv = models.BooleanField(default=True)  # inaktiv = går inte att välja
    skapad = models.DateTimeField(auto_now_add=True)
    uppdaterad = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "remissmall"
        verbose_name_plural = "remissmallar"
        ordering = ["organisation", "namn"]
        unique_together = ["organisation", "namn"]

    def __str__(self):
        return f"{self.namn} ({self.organisation})"

    @property
    def faltnamn(self):
        """Namnen på mallens fält, t.ex. {"rokare", "allergier"}."""
        return {f.get("namn") for f in self.falt if isinstance(f, dict)}


class Remiss(models.Model):
    """En remiss från en avsändare till en grupp i en organisation.

    Inom gruppen kan remissen tilldelas en handläggare.
    Ett utkast har ännu ingen mottagare som ser det.
    """

    class Prioritet(models.TextChoices):
        # Mottagaren sätter prioriteten. Tom = "Saknar prio".
        PRIO_1 = "1", "Prio 1"
        PRIO_2 = "2", "Prio 2"
        PRIO_3 = "3", "Prio 3"

    class Status(models.TextChoices):
        UTKAST = "utkast", "Utkast"
        SKICKAD = "skickad", "Skickad"
        LEVERERAD = "levererad", "Levererad"
        OPPNAD = "oppnad", "Öppnad"
        KOMPLETTERING = "komplettering", "Komplettering begärd"
        VANTELISTA = "vantelista", "Väntelista"
        BESVARAD = "besvarad", "Besvarad"
        AVVISAD = "avvisad", "Avvisad"

    Remisstyp = Remisstyp  # så att man kan skriva Remiss.Remisstyp.NYBESOK

    # Vem remissen gäller
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,  # en patient med remisser kan inte raderas
        related_name="remisser",
    )

    # Avsändare
    avsandare = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="skickade_remisser",
    )
    avsandare_grupp = models.ForeignKey(
        "accounts.Grupp",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="skickade_remisser",  # kompletteringar syns även här
    )

    # Mottagare: alltid en grupp (tom bara i ett utkast)
    mottagare_grupp = models.ForeignKey(
        "accounts.Grupp",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mottagna_remisser",
    )
    # Den i gruppen som handlägger remissen. Tom = otilldelad.
    handlaggare = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="handlagda_remisser",
    )

    # Innehåll
    remisstyp = models.CharField(
        max_length=20, choices=Remisstyp.choices, default=Remisstyp.NYBESOK
    )
    anledning = models.TextField(blank=True)  # anledning till remiss
    symtombeskrivning = models.TextField(blank=True)
    mall = models.ForeignKey(
        Remissmall,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="remisser",
    )
    mall_data = models.JSONField(default=dict, blank=True)  # svaren på mallens frågor
    # TODO: bilagor kommer från filer-delen (documents)

    # Sortering och status
    prioritet = models.CharField(
        max_length=1, choices=Prioritet.choices, blank=True  # tom = saknar prio
    )
    taggar = models.ManyToManyField(Tagg, blank=True, related_name="remisser")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.UTKAST
    )
    fran_patient = models.BooleanField(default=False)  # patientremisser går till allmän grupp

    # Tider
    skapad = models.DateTimeField(auto_now_add=True)
    uppdaterad = models.DateTimeField(auto_now=True)
    skickad = models.DateTimeField(null=True, blank=True)  # tom = fortfarande utkast

    # Sätts av koden i services.py varje gång remissen når en mottagare
    # (första leveransen, efter vidarebefordran och efter komplettering).
    # Tom = har aldrig levererats, t.ex. skickad till en grupp som ingen bevakar.
    levererad = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "remiss"
        verbose_name_plural = "remisser"
        ordering = ["-skapad"]  # nyast först
        constraints = [
            # Bara ett utkast får sakna mottagande grupp
            models.CheckConstraint(
                condition=(
                    models.Q(status="utkast") | models.Q(mottagare_grupp__isnull=False)
                ),
                name="remiss_skickad_har_grupp",
            ),
        ]

    def __str__(self):
        return f"{self.remissnummer} – {self.patient}"

    @property
    def remissnummer(self):
        """T.ex. REM-2026-00018. Räknas ut från år och id, sparas inte."""
        if self.pk is None:
            return "REM-ny"
        ar = self.skapad.year if self.skapad else ""
        return f"REM-{ar}-{self.pk:05d}"

    @property
    def prioritet_text(self):
        """'Prio 1' osv., eller 'Saknar prio'."""
        return self.get_prioritet_display() if self.prioritet else "Saknar prio"

    @property
    def mottagande_organisation(self):
        """Organisationen som har remissen just nu (via gruppen)."""
        if self.mottagare_grupp_id:
            return self.mottagare_grupp.organisation
        return None


class Svar(models.Model):
    """Ett svar på en remiss: bedömning, komplettering eller avvisning.

    En remiss kan ha många svar, t.ex. begäran om komplettering,
    sedan kompletteringen, sist bedömningen.
    """

    class Typ(models.TextChoices):
        BEDOMNING = "bedomning", "Bedömning"
        BEGARAN_KOMPLETTERING = "begaran_komplettering", "Begäran om komplettering"
        KOMPLETTERING = "komplettering", "Komplettering"
        AVVISNING = "avvisning", "Avvisning"

    remiss = models.ForeignKey(
        Remiss,
        on_delete=models.PROTECT,  # en remiss med svar kan inte raderas
        related_name="svar",
    )
    typ = models.CharField(max_length=30, choices=Typ.choices)
    text = models.TextField()  # obligatoriskt, en avvisning måste förklaras
    forfattare = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="skrivna_svar",
    )
    skapad = models.DateTimeField(auto_now_add=True)
    # TODO: bilagor (filer och bilder) kommer från filer-delen

    class Meta:
        verbose_name = "svar"
        verbose_name_plural = "svar"
        ordering = ["skapad"]  # äldst först, så det läses som en konversation

    def __str__(self):
        return f"{self.get_typ_display()} på remiss {self.remiss_id}"

class Oppning(models.Model):
    """Vem som har öppnat en remiss och när.

    En rad per person och remiss. Varje enskild öppning loggas
    dessutom i aktivitetsloggen (audit.Aktivitet).
    """

    remiss = models.ForeignKey(
        Remiss,
        on_delete=models.PROTECT,
        related_name="oppningar",  # remiss.oppningar.all() = vilka som har öppnat
    )
    anvandare = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,  # spåret av vem som öppnat ska finnas kvar
        related_name="oppningar",
    )
    forst_oppnad = models.DateTimeField(auto_now_add=True)  # sätts en gång
    senast_oppnad = models.DateTimeField(auto_now=True)     # uppdateras vid varje save()

    class Meta:
        verbose_name = "öppning"
        verbose_name_plural = "öppningar"
        ordering = ["forst_oppnad"]
        unique_together = ["remiss", "anvandare"]  # en rad per person och remiss

    def __str__(self):
        return f"{self.anvandare} öppnade remiss {self.remiss_id}"

class Vidarebefordran(models.Model):
    """
    Historik när en remiss flyttas till en annan grupp.

    Själva flytten görs genom att ändra mottagare_grupp på Remiss.
    Den här raden sparar varifrån, vart, av vem och varför.
    """

    remiss = models.ForeignKey(
        Remiss,
        on_delete=models.PROTECT,
        related_name="vidarebefordringar",
    )
    utford_av = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="utforda_vidarebefordringar",
    )
    fran_grupp = models.ForeignKey(
        "accounts.Grupp",
        on_delete=models.PROTECT,
        related_name="vidarebefordringar_fran",
    )
    till_grupp = models.ForeignKey(
        "accounts.Grupp",
        on_delete=models.PROTECT,
        related_name="vidarebefordringar_till",
    )

    meddelande = models.TextField(blank=True)  # t.ex. "Fel avdelning, det här är glaukom"
    tidpunkt = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "vidarebefordran"
        verbose_name_plural = "vidarebefordringar"
        ordering = ["tidpunkt"]  # äldst först, så man ser vägen remissen tog

    def __str__(self):
        return f"Remiss {self.remiss_id}: {self.fran_grupp} → {self.till_grupp}"


class Omnamnande(models.Model):
    """När en kollega taggar en annan på en remiss, t.ex. "@Erik detta är din patient".

    Remissen flyttas inte, mottagaren får bara en notis.
    """

    remiss = models.ForeignKey(
        Remiss,
        on_delete=models.PROTECT,
        related_name="omnamnanden",
    )
    fran = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="skickade_omnamnanden",
    )
    till = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="mottagna_omnamnanden",
    )
    meddelande = models.TextField(blank=True)  # t.ex. "Detta är din patient"
    last = models.BooleanField(default=False)  # har mottagaren sett det?
    skapad = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "omnämnande"
        verbose_name_plural = "omnämnanden"
        ordering = ["-skapad"]  # nyast först, som notiser

    def __str__(self):
        return f"{self.fran} → {self.till} (remiss {self.remiss_id})"
