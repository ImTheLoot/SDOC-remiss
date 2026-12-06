import datetime

from django.test import TestCase

from accounts.models import Inkorg, User, Verksamhet
from referrals.models import Patient, Remiss, Tagg

from .logg import logga
from .models import Aktivitet

H = Aktivitet.Handelse


class LoggaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ogon = Verksamhet.objects.create(namn="Ögonkliniken")
        cls.vc = Verksamhet.objects.create(namn="Vårdcentralen")
        cls.lakare = User.objects.create_user(
            "199001011234", "x", yrkesroll="lakare", verksamhet=cls.ogon
        )
        cls.distriktslakare = User.objects.create_user(
            "199002021234", "x", yrkesroll="distriktslakare", verksamhet=cls.vc
        )
        cls.patientkonto = User.objects.create_user("198001011111", "x")  # ingen verksamhet
        cls.patient = Patient.objects.create(
            personnummer="198001011111",
            fornamn="Pelle",
            efternamn="Patient",
            fodelsedatum=datetime.date(1980, 1, 1),
        )
        cls.retina = Inkorg.objects.create(namn="Retina", verksamhet=cls.ogon)

    def test_med_remiss_hamnar_hos_mottagande_verksamhet(self):
        # Distriktsläkaren på vårdcentralen skickar till ögonklinikens inkorg
        remiss = Remiss.objects.create(
            patient=self.patient, avsandare=self.distriktslakare, mottagare_inkorg=self.retina
        )
        rad = logga(H.OPPNAD, self.distriktslakare, remiss)
        self.assertEqual(rad.verksamhet, self.ogon)

    def test_remiss_till_person_hamnar_hos_personens_verksamhet(self):
        remiss = Remiss.objects.create(
            patient=self.patient, avsandare=self.distriktslakare, mottagare_person=self.lakare
        )
        self.assertEqual(logga(H.LEVERERAD, None, remiss).verksamhet, self.ogon)

    def test_utan_remiss_hamnar_hos_anvandarens_verksamhet(self):
        rad = logga(H.INLOGGNING, self.distriktslakare)
        self.assertEqual(rad.verksamhet, self.vc)
        self.assertIsNone(rad.remiss)

    def test_vald_verksamhet_gar_fore(self):
        rad = logga(H.INLOGGNING, self.lakare, verksamhet=self.vc)
        self.assertEqual(rad.verksamhet, self.vc)

    def test_patient_utan_verksamhet(self):
        rad = logga(H.INLOGGNING, self.patientkonto)
        self.assertIsNone(rad.verksamhet)

    def test_systemet_utan_anvandare(self):
        rad = logga(H.ANDRAD_AV_ADMIN, beskrivning="Nattlig kontroll")
        self.assertIsNone(rad.anvandare)
        self.assertIsNone(rad.verksamhet)
        self.assertEqual(rad.beskrivning, "Nattlig kontroll")

    def test_raden_sparas(self):
        logga(H.INLOGGNING, self.lakare)
        self.assertEqual(Aktivitet.objects.filter(anvandare=self.lakare).count(), 1)


class AdminSkrivskyddTest(TestCase):
    """Loggen ska gå att läsa i admin men aldrig ändras, inte ens av en superuser."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser("190001010000", "x")
        cls.rad = logga(H.INLOGGNING, cls.superuser, beskrivning="Original")

    def setUp(self):
        self.client.force_login(self.superuser)

    def test_listan_gar_att_lasa(self):
        svar = self.client.get("/admin/audit/aktivitet/")
        self.assertEqual(svar.status_code, 200)

    def test_en_rad_gar_att_lasa(self):
        svar = self.client.get(f"/admin/audit/aktivitet/{self.rad.pk}/change/")
        self.assertEqual(svar.status_code, 200)
        self.assertNotContains(svar, 'name="_save"')  # ingen Spara-knapp

    def test_kan_inte_lagga_till(self):
        svar = self.client.get("/admin/audit/aktivitet/add/")
        self.assertEqual(svar.status_code, 403)

    def test_kan_inte_andra(self):
        svar = self.client.post(
            f"/admin/audit/aktivitet/{self.rad.pk}/change/",
            {"handelse": H.INLOGGNING, "beskrivning": "Ändrad"},
        )
        self.assertEqual(svar.status_code, 403)
        self.rad.refresh_from_db()
        self.assertEqual(self.rad.beskrivning, "Original")

    def test_kan_inte_radera(self):
        svar = self.client.post(
            f"/admin/audit/aktivitet/{self.rad.pk}/delete/", {"post": "yes"}
        )
        self.assertEqual(svar.status_code, 403)
        self.assertTrue(Aktivitet.objects.filter(pk=self.rad.pk).exists())

    def test_massradering_finns_inte(self):
        svar = self.client.get("/admin/audit/aktivitet/")
        self.assertNotContains(svar, "delete_selected")


class InloggningTest(TestCase):
    """Inloggningar loggas automatiskt via Djangos signaler."""

    @classmethod
    def setUpTestData(cls):
        cls.ogon = Verksamhet.objects.create(namn="Ögonkliniken")
        cls.lakare = User.objects.create_user(
            "199001011234", "hemligt", yrkesroll="lakare", verksamhet=cls.ogon
        )

    def test_lyckad_inloggning_loggas(self):
        self.assertTrue(self.client.login(personnummer="199001011234", password="hemligt"))
        rad = Aktivitet.objects.get(handelse=H.INLOGGNING)
        self.assertEqual(rad.anvandare, self.lakare)
        self.assertEqual(rad.verksamhet, self.ogon)
        self.assertIsNone(rad.remiss)

    def test_inloggning_via_admin_loggas(self):
        # Admin släpper bara in is_staff-konton
        it = User.objects.create_user("199101011234", "hemligt", is_staff=True)
        self.client.post(
            "/admin/login/?next=/admin/",
            {"username": "199101011234", "password": "hemligt"},
        )
        self.assertTrue(
            Aktivitet.objects.filter(handelse=H.INLOGGNING, anvandare=it).exists()
        )

    def test_fel_losenord_loggas_pa_kontot(self):
        self.assertFalse(self.client.login(personnummer="199001011234", password="fel"))
        rad = Aktivitet.objects.get(handelse=H.INLOGGNING_MISSLYCKAD)
        self.assertEqual(rad.anvandare, self.lakare)
        self.assertFalse(Aktivitet.objects.filter(handelse=H.INLOGGNING).exists())

    def test_okant_personnummer_loggas_utan_anvandare(self):
        self.client.login(personnummer="200001019999", password="x")
        rad = Aktivitet.objects.get(handelse=H.INLOGGNING_MISSLYCKAD)
        self.assertIsNone(rad.anvandare)
        self.assertNotIn("200001019999", rad.beskrivning)

    def test_losenordet_sparas_aldrig(self):
        self.client.login(personnummer="199001011234", password="fel-losenord-123")
        for rad in Aktivitet.objects.all():
            self.assertNotIn("fel-losenord-123", rad.beskrivning)


class AdminAndringTest(TestCase):
    """Ändringar i Django admin hamnar i aktivitetsloggen som ANDRAD_AV_ADMIN."""

    @classmethod
    def setUpTestData(cls):
        cls.ogon = Verksamhet.objects.create(namn="Ögonkliniken")
        cls.admin = User.objects.create_superuser("190001010000", "x", verksamhet=cls.ogon)
        cls.lakare = User.objects.create_user(
            "199001011234", "x", yrkesroll="lakare", verksamhet=cls.ogon
        )
        cls.retina = Inkorg.objects.create(namn="Retina", verksamhet=cls.ogon)

    def setUp(self):
        self.client.force_login(self.admin)

    def admin_rader(self):
        return Aktivitet.objects.filter(handelse=H.ANDRAD_AV_ADMIN)

    def test_lagga_till_loggas(self):
        svar = self.client.post("/admin/accounts/verksamhet/add/", {"namn": "Vårdcentralen"})
        self.assertEqual(svar.status_code, 302)  # 302 = sparat, skickas vidare
        rad = self.admin_rader().get()
        ny = Verksamhet.objects.get(namn="Vårdcentralen")
        self.assertEqual(rad.anvandare, self.admin)
        self.assertEqual(rad.verksamhet, ny)
        self.assertIn("Lade till", rad.beskrivning)
        self.assertIn("Vårdcentralen", rad.beskrivning)

    def test_andra_loggas_med_vilka_falt(self):
        # Admin flyttar en obevakad inkorg till en läkare (från planen)
        svar = self.client.post(
            f"/admin/accounts/inkorg/{self.retina.pk}/change/",
            {
                "namn": "Retina",
                "verksamhet": self.ogon.pk,
                "beskrivning": "",
                "omdirigera_till": self.lakare.pk,
            },
        )
        self.assertEqual(svar.status_code, 302)
        rad = self.admin_rader().get()
        self.assertEqual(rad.verksamhet, self.ogon)
        self.assertIn("Ändrade", rad.beskrivning)
        self.assertIn("omdirigera", rad.beskrivning.lower())

    def test_massradering_loggar_en_rad_per_objekt(self):
        taggar = [
            Tagg.objects.create(verksamhet=self.ogon, namn=namn)
            for namn in ["Katarakt", "Glaukom"]
        ]
        svar = self.client.post(
            "/admin/referrals/tagg/",
            {
                "action": "delete_selected",
                "_selected_action": [t.pk for t in taggar],
                "post": "yes",
            },
        )
        self.assertEqual(svar.status_code, 302)
        self.assertEqual(Tagg.objects.count(), 0)
        rader = self.admin_rader()
        self.assertEqual(rader.count(), 2)
        self.assertTrue(all("Raderade" in r.beskrivning for r in rader))

    def test_andring_pa_remiss_kopplas_till_remissen(self):
        patient = Patient.objects.create(
            personnummer="198001011111", fornamn="P", efternamn="Q",
            fodelsedatum=datetime.date(1980, 1, 1),
        )
        remiss = Remiss.objects.create(
            patient=patient, avsandare=self.lakare, mottagare_inkorg=self.retina
        )
        svar = self.client.post(
            f"/admin/referrals/remiss/{remiss.pk}/delete/", {"post": "yes"}
        )
        self.assertEqual(svar.status_code, 302)
        rad = self.admin_rader().get()
        self.assertEqual(rad.verksamhet, self.ogon)
        self.assertIsNone(rad.remiss)  # remissen är raderad, länken nollställs

    def test_alla_projektets_adminsidor_loggar(self):
        """Fångar nya admin-sidor som glömmer mixinen."""
        from django.contrib import admin as django_admin

        from .mixins import LoggaAdminMixin

        for modell, modeladmin in django_admin.site._registry.items():
            app = modell._meta.app_label
            if app in {"accounts", "referrals", "documents"}:
                with self.subTest(modell=modell._meta.label):
                    self.assertIsInstance(modeladmin, LoggaAdminMixin)
