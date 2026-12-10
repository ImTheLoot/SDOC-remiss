from django.conf import settings
from django.db import models


class Aktivitet(models.Model):
    """En rad i aktivitetsloggen: vem gjorde vad, med vilken sak och när.

    Admin använder den för att se t.ex. om en remiss har kommit fram
    och vem som har öppnat den. Går att filtrera på person, händelse,
    entitetstyp, grupp och tid (se audit/queries.py).
    """

    class Handelse(models.TextChoices):
        INLOGGNING = "inloggning", "Inloggning"
        INLOGGNING_MISSLYCKAD = "inloggning_misslyckad", "Misslyckad inloggning"
        UTLOGGNING = "utloggning", "Utloggning"
        UTKAST_SPARAT = "utkast_sparat", "Utkast sparat"
        REMISS_SKICKAD = "remiss_skickad", "Remiss skickad"
        LEVERERAD = "levererad", "Remiss levererad till grupp"
        OPPNAD = "oppnad", "Öppnad"
        TILLDELAD = "tilldelad", "Handläggare ändrad"
        PRIORITET_SATT = "prioritet_satt", "Prioritet satt"
        VANTELISTA = "vantelista", "Satt på väntelista"
        BESVARAD = "besvarad", "Besvarad"
        KOMPLETTERING_BEGARD = "komplettering_begard", "Komplettering begärd"
        KOMPLETTERAD = "kompletterad", "Komplettering skickad"
        AVVISAD = "avvisad", "Avvisad"
        VIDAREBEFORDRAD = "vidarebefordrad", "Vidarebefordrad"
        OMNAMND = "omnamnd", "Kollega taggad"
        ANDRAD_AV_ADMIN = "andrad_av_admin", "Ändrad av admin"
        FIL_UPPLADDAD = "fil_uppladdad", "Fil uppladdad"
        FIL_NEDLADDAD = "fil_nedladdad", "Fil nedladdad"
        FIL_BORTTAGEN = "fil_borttagen", "Fil borttagen"
        FIL_SAKNAS = "fil_saknas", "Fil saknas på disk"
        PDF_EXPORTERAD = "pdf_exporterad", "PDF exporterad"
        ATKOMST_NEKAD = "atkomst_nekad", "Åtkomst nekad"

    class Entitetstyp(models.TextChoices):
        """Vad raden gäller. Används av filtret "Entitetstyp"."""

        REMISS = "remiss", "Remiss"
        ANVANDARE = "anvandare", "Användare"
        GRUPP = "grupp", "Grupp"
        ORGANISATION = "organisation", "Organisation"
        PATIENT = "patient", "Patient"
        REMISSMALL = "remissmall", "Remissmall"
        TAGG = "tagg", "Tagg"
        INLOGGNING = "inloggning", "Inloggning"
        OVRIGT = "ovrigt", "Övrigt"

    anvandare = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,  # användare med loggrader kan inte raderas, avaktivera i stället
        null=True,
        blank=True,  # tom = systemet gjorde det
        related_name="aktiviteter",
    )
    organisation = models.ForeignKey(
        "accounts.Organisation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="aktiviteter",  # admin ser bara sin egen organisations logg
    )
    handelse = models.CharField(max_length=30, choices=Handelse.choices)
    remiss = models.ForeignKey(
        "referrals.Remiss",
        on_delete=models.PROTECT,  # loggen får aldrig tappa vilken remiss raden gäller
        null=True,
        blank=True,  # tom för händelser som inte gäller en remiss, t.ex. inloggning
        related_name="aktiviteter",
    )
    grupp = models.ForeignKey(
        "accounts.Grupp",
        on_delete=models.PROTECT,  # grupper inaktiveras, de raderas inte
        null=True,
        blank=True,  # vilken grupp raden gäller, för filtret "Grupp"
        related_name="aktiviteter",
    )
    entitetstyp = models.CharField(
        max_length=20, choices=Entitetstyp.choices, default=Entitetstyp.OVRIGT
    )
    entitet_id = models.CharField(max_length=50, blank=True)  # id på saken raden gäller
    beskrivning = models.TextField(blank=True)
    tidpunkt = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "aktivitet"
        verbose_name_plural = "aktiviteter"
        ordering = ["-tidpunkt"]  # nyast först
        # Index gör det snabbt att hitta rader när loggen blir stor.
        # Varje index matchar ett sätt loggen söks på (se audit/queries.py).
        indexes = [
            # Organisationsadminens logg, nyast först
            models.Index(fields=["organisation", "-tidpunkt"], name="akt_organisation_tid_idx"),
            # En remiss tidslinje, äldst först
            models.Index(fields=["remiss", "tidpunkt"], name="akt_remiss_tid_idx"),
            # "Vad har den här personen gjort?", nyast först
            models.Index(fields=["anvandare", "-tidpunkt"], name="akt_anvandare_tid_idx"),
            # Filtret "Grupp", nyast först
            models.Index(fields=["grupp", "-tidpunkt"], name="akt_grupp_tid_idx"),
            # Hela loggen för superuser, och filtrering på tid
            models.Index(fields=["-tidpunkt"], name="akt_tid_idx"),
        ]

    def __str__(self):
        vem = self.anvandare or "System"
        return f"{self.tidpunkt:%Y-%m-%d %H:%M} {vem}: {self.get_handelse_display()}"
