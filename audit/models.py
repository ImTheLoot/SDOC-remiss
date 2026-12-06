from django.conf import settings
from django.db import models


class Aktivitet(models.Model):
    """En rad i aktivitetsloggen: vem gjorde vad, med vilken remiss och när.

    Admin använder den för att se t.ex. om en remiss har kommit fram
    och vem som har öppnat den.
    """

    class Handelse(models.TextChoices):
        INLOGGNING = "inloggning", "Inloggning"
        INLOGGNING_MISSLYCKAD = "inloggning_misslyckad", "Misslyckad inloggning"
        REMISS_SKAPAD = "remiss_skapad", "Remiss skapad"
        LEVERERAD = "levererad", "Levererad"
        OPPNAD = "oppnad", "Öppnad"
        BESVARAD = "besvarad", "Besvarad"
        KOMPLETTERING_BEGARD = "komplettering_begard", "Komplettering begärd"
        KOMPLETTERAD = "kompletterad", "Komplettering skickad"
        AVVISAD = "avvisad", "Avvisad"
        VIDAREBEFORDRAD = "vidarebefordrad", "Vidarebefordrad"
        OMNAMND = "omnamnd", "Kollega taggad"
        ANDRAD_AV_ADMIN = "andrad_av_admin", "Ändrad av admin"

    anvandare = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,  # loggen ska finnas kvar även om användaren tas bort
        null=True,
        blank=True,  # tom = systemet gjorde det
        related_name="aktiviteter",
    )
    verksamhet = models.ForeignKey(
        "accounts.Verksamhet",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="aktiviteter",  # admin ser bara sin egen verksamhets logg
    )
    handelse = models.CharField(max_length=30, choices=Handelse.choices)
    remiss = models.ForeignKey(
        "referrals.Remiss",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,  # tom för händelser som inte gäller en remiss, t.ex. inloggning
        related_name="aktiviteter",
    )
    beskrivning = models.TextField(blank=True)
    tidpunkt = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "aktivitet"
        verbose_name_plural = "aktiviteter"
        ordering = ["-tidpunkt"]  # nyast först

    def __str__(self):
        vem = self.anvandare or "System"
        return f"{self.tidpunkt:%Y-%m-%d %H:%M} {vem}: {self.get_handelse_display()}"
