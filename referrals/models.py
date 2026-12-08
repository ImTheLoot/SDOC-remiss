from django.conf import settings
from django.db import models


class Patient(models.Model):
    """
    En patients uppgifter i vården.

    Inte samma sak som inloggningskontot: alla patienter loggar inte in,
    och en läkare kan också vara patient. Kopplingen görs via 'konto'.

    """
    personnummer = models.CharField(max_length=12, unique=True)  # ÅÅÅÅMMDDXXXX
    fornamn = models.CharField(max_length=100)
    efternamn = models.CharField(max_length=100)
    fodelsedatum = models.DateField()
    telefon = models.CharField(max_length=20, blank=True)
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


class Tagg(models.Model):
    """
    En kategori som admin skapar för sin verksamhet, t.ex. en sjukdom eller
    ett tillstånd som "Katarakt" eller "Diabetes".
    """
    verksamhet = models.ForeignKey(
        "accounts.Verksamhet",
        on_delete=models.CASCADE,
        related_name="taggar",
    )
    namn = models.CharField(max_length=100)
    farg = models.CharField(max_length=7, default="#888888")  # hex-färg, t.ex. "#3b82f6"

    class Meta:
        verbose_name = "tagg"
        verbose_name_plural = "taggar"
        ordering = ["namn"]
        unique_together = ["verksamhet", "namn"]  # samma namn bara en gång per klinik

    def __str__(self):
        return self.namn


class Remiss(models.Model):
    """En remiss från en avsändare till en person eller en inkorg."""

    class Prioritet(models.TextChoices):
        AKUT = "akut", "Akut (inom 1 dag)"
        HOG = "hog", "Hög (inom 1 vecka)"
        NORMAL = "normal", "Normal (inom 1 månad)"
        LAG = "lag", "Låg (inom 3 månader)"

    class Status(models.TextChoices):
        SKICKAD = "skickad", "Skickad"
        LEVERERAD = "levererad", "Levererad"
        OPPNAD = "oppnad", "Öppnad"
        KOMPLETTERING = "komplettering", "Komplettering begärd"
        BESVARAD = "besvarad", "Besvarad"
        AVVISAD = "avvisad", "Avvisad"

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
    avsandare_inkorg = models.ForeignKey(
        "accounts.Inkorg",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="skickade_remisser",  # kompletteringar syns även här
    )

    # Mottagare: antingen en person ELLER en inkorg
    mottagare_person = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mottagna_remisser",
    )
    mottagare_inkorg = models.ForeignKey(
        "accounts.Inkorg",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mottagna_remisser",
    )

    # Innehåll
    text = models.TextField(blank=True)
    mall_data = models.JSONField(default=dict, blank=True)  # svaren på mallens frågor
    # TODO: när filer/mallar-delen finns, lägg till:
    #   mall = models.ForeignKey("documents.Mall", ...)
    #   journaler = models.ManyToManyField("documents.Journal", ...)

    # Sortering och status
    prioritet = models.CharField(
        max_length=10, choices=Prioritet.choices, default=Prioritet.NORMAL
    )
    taggar = models.ManyToManyField(Tagg, blank=True, related_name="remisser")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.SKICKAD
    )
    fran_patient = models.BooleanField(default=False)  # patientremisser går till allmän inkorg

    # Tider, sätts automatiskt
    skapad = models.DateTimeField(auto_now_add=True)
    uppdaterad = models.DateTimeField(auto_now=True)

    # Sätts av koden i services.py varje gång remissen når en mottagare
    # (första leveransen, efter vidarebefordran och efter komplettering).
    # Tom = har aldrig levererats, t.ex. skickad till en inkorg som ingen bevakar.
    levererad = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "remiss"
        verbose_name_plural = "remisser"
        ordering = ["-skapad"]  # nyast först
        constraints = [
            # Exakt en mottagare: antingen en person eller en inkorg, aldrig båda/ingen
            models.CheckConstraint(
                condition=(
                    models.Q(mottagare_person__isnull=False, mottagare_inkorg__isnull=True)
                    | models.Q(mottagare_person__isnull=True, mottagare_inkorg__isnull=False)
                ),
                name="remiss_exakt_en_mottagare",
            ),
        ]

    def __str__(self):
        return f"Remiss {self.id} – {self.patient}"

    @property
    def mottagande_verksamhet(self):
        """Verksamheten som har remissen just nu (via inkorgen eller personen)."""
        if self.mottagare_inkorg_id:
            return self.mottagare_inkorg.verksamhet
        if self.mottagare_person_id:
            return self.mottagare_person.verksamhet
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
    Historik när en remiss flyttas till en annan person eller inkorg.

    Själva flytten görs genom att ändra mottagaren på Remiss.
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

    # Varifrån (en av dem är ifylld)
    fran_person = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vidarebefordringar_fran",
    )
    fran_inkorg = models.ForeignKey(
        "accounts.Inkorg",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vidarebefordringar_fran",
    )

    # Vart (en av dem är ifylld)
    till_person = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vidarebefordringar_till",
    )
    till_inkorg = models.ForeignKey(
        "accounts.Inkorg",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vidarebefordringar_till",
    )

    meddelande = models.TextField(blank=True)  # t.ex. "Fel avdelning, det här är glaukom"
    tidpunkt = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "vidarebefordran"
        verbose_name_plural = "vidarebefordringar"
        ordering = ["tidpunkt"]  # äldst först, så man ser vägen remissen tog

    def __str__(self):
        fran = self.fran_person or self.fran_inkorg
        till = self.till_person or self.till_inkorg
        return f"Remiss {self.remiss_id}: {fran} → {till}"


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
