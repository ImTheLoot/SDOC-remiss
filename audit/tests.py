import datetime

from django.test import TestCase

from accounts.models import Inkorg, User, Verksamhet
from referrals.models import Patient, Remiss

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
