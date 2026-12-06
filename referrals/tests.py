import datetime

from django.test import TestCase

from accounts.models import Inkorg, User, Verksamhet
from audit.models import Aktivitet

from .models import Oppning, Patient, Remiss, Svar, Tagg
from .services import EjBehorig, OgiltigStatus, avvisa, besvara, oppna, skicka_patientremiss, skicka_remiss

S = Remiss.Status
H = Aktivitet.Handelse


class RemissTestCase(TestCase):
    """Gemensam testdata: en verksamhet med personal, inkorgar och en patient."""

    @classmethod
    def setUpTestData(cls):
        # Körs en gång för hela klassen. Varje test rullas tillbaka efteråt.
        cls.ogon = Verksamhet.objects.create(namn="Ögonkliniken")

        cls.lakare = User.objects.create_user(
            "199001011234", "x", yrkesroll="lakare", verksamhet=cls.ogon
        )
        cls.skoterska = User.objects.create_user(
            "199002021234", "x", yrkesroll="sjukskoterska", verksamhet=cls.ogon
        )
        cls.anna = User.objects.create_user(
            "199003031234", "x", yrkesroll="lakare", verksamhet=cls.ogon
        )
        cls.utomstaende = User.objects.create_user(
            "199004041234", "x", yrkesroll="lakare", verksamhet=cls.ogon
        )

        cls.patientkonto = User.objects.create_user("198001011111", "x")
        cls.patient = Patient.objects.create(
            personnummer="198001011111",
            fornamn="Pelle",
            efternamn="Patient",
            fodelsedatum=datetime.date(1980, 1, 1),
            konto=cls.patientkonto,
        )

        cls.retina = Inkorg.objects.create(namn="Retina", verksamhet=cls.ogon)
        cls.retina.medlemmar.add(cls.lakare)
        cls.tom = Inkorg.objects.create(namn="Glaukom", verksamhet=cls.ogon)  # ingen medlem
        cls.allman = Inkorg.objects.create(
            namn="Allmän", verksamhet=cls.ogon, ar_allman=True
        )
        cls.allman.medlemmar.add(cls.skoterska)

        cls.katarakt = Tagg.objects.create(verksamhet=cls.ogon, namn="Katarakt")


class SkickaRemissTest(RemissTestCase):
    def test_till_inkorg_med_medlemmar_blir_levererad(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina, text="Synnedsättning")
        self.assertEqual(r.status, S.LEVERERAD)
        self.assertIsNotNone(r.levererad)

    def test_till_person_blir_levererad(self):
        r = skicka_remiss(self.skoterska, self.patient, self.lakare)
        self.assertEqual(r.status, S.LEVERERAD)
        self.assertEqual(r.mottagare_person, self.lakare)
        self.assertIsNone(r.mottagare_inkorg)

    def test_till_obevakad_inkorg_stannar_som_skickad(self):
        r = skicka_remiss(self.skoterska, self.patient, self.tom)
        self.assertEqual(r.status, S.SKICKAD)
        self.assertIsNone(r.levererad)

    def test_obevakad_inkorg_med_omdirigering_blir_levererad(self):
        self.tom.omdirigera_till = self.anna
        self.tom.save()
        r = skicka_remiss(self.skoterska, self.patient, self.tom)
        self.assertEqual(r.status, S.LEVERERAD)
        self.assertEqual(r.mottagare_inkorg, self.tom)  # remissen flyttas inte

    def test_till_inaktiv_person_stannar_som_skickad(self):
        self.anna.is_active = False
        self.anna.save()
        r = skicka_remiss(self.skoterska, self.patient, self.anna)
        self.assertEqual(r.status, S.SKICKAD)

    def test_taggar_och_prioritet_sparas(self):
        r = skicka_remiss(
            self.skoterska, self.patient, self.retina,
            prioritet=Remiss.Prioritet.AKUT, taggar=[self.katarakt],
        )
        self.assertEqual(r.prioritet, Remiss.Prioritet.AKUT)
        self.assertEqual(list(r.taggar.all()), [self.katarakt])

    def test_loggar_skapad_och_levererad(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        handelser = list(
            Aktivitet.objects.filter(remiss=r).order_by("id").values_list("handelse", flat=True)
        )
        self.assertEqual(handelser, [H.REMISS_SKAPAD, H.LEVERERAD])
        leverans = Aktivitet.objects.get(remiss=r, handelse=H.LEVERERAD)
        self.assertIsNone(leverans.anvandare)  # systemet levererade
        self.assertEqual(leverans.verksamhet, self.ogon)

    def test_patient_far_inte_anvanda_personalfunktionen(self):
        with self.assertRaises(EjBehorig):
            skicka_remiss(self.patientkonto, self.patient, self.retina)
        self.assertEqual(Remiss.objects.count(), 0)

    def test_avsandarinkorg_kraver_medlemskap(self):
        with self.assertRaises(EjBehorig):
            skicka_remiss(
                self.skoterska, self.patient, self.lakare, avsandare_inkorg=self.retina
            )


class SkickaPatientremissTest(RemissTestCase):
    def test_hamnar_i_allman_inkorg(self):
        r = skicka_patientremiss(self.patientkonto, self.ogon, "Ont i ögat")
        self.assertEqual(r.mottagare_inkorg, self.allman)
        self.assertEqual(r.patient, self.patient)
        self.assertTrue(r.fran_patient)
        self.assertEqual(r.status, S.LEVERERAD)

    def test_inga_taggar_och_normal_prioritet(self):
        r = skicka_patientremiss(self.patientkonto, self.ogon, "Ont i ögat")
        self.assertEqual(r.taggar.count(), 0)
        self.assertEqual(r.prioritet, Remiss.Prioritet.NORMAL)

    def test_konto_utan_patient_far_inte_skicka(self):
        with self.assertRaises(EjBehorig):
            skicka_patientremiss(self.lakare, self.ogon, "Hej")

    def test_verksamhet_utan_allman_inkorg_ger_fel(self):
        annan = Verksamhet.objects.create(namn="Vårdcentralen")
        with self.assertRaises(ValueError):
            skicka_patientremiss(self.patientkonto, annan, "Hej")
        self.assertEqual(Remiss.objects.count(), 0)


class OppnaTest(RemissTestCase):
    def setUp(self):
        # Körs före varje test: en ny remiss till Retina
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)

    def test_mottagare_oppnar_status_blir_oppnad(self):
        oppna(self.remiss, self.lakare)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.OPPNAD)

    def test_avsandaren_oppnar_status_oforandrad(self):
        oppna(self.remiss, self.skoterska)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.LEVERERAD)

    def test_patienten_kan_se_sin_remiss_utan_att_andra_status(self):
        oppna(self.remiss, self.patientkonto)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.LEVERERAD)

    def test_utomstaende_far_inte_oppna(self):
        with self.assertRaises(EjBehorig):
            oppna(self.remiss, self.utomstaende)
        self.assertFalse(Oppning.objects.filter(anvandare=self.utomstaende).exists())

    def test_omdirigerad_person_far_oppna(self):
        self.tom.omdirigera_till = self.anna
        self.tom.save()
        r = skicka_remiss(self.skoterska, self.patient, self.tom)
        oppna(r, self.anna)
        r.refresh_from_db()
        self.assertEqual(r.status, S.OPPNAD)

    def test_tva_oppningar_ger_en_rad_men_uppdaterad_tid(self):
        oppna(self.remiss, self.lakare)
        forsta = Oppning.objects.get(remiss=self.remiss, anvandare=self.lakare)
        oppna(self.remiss, self.lakare)
        andra = Oppning.objects.get(remiss=self.remiss, anvandare=self.lakare)
        self.assertEqual(
            Oppning.objects.filter(remiss=self.remiss, anvandare=self.lakare).count(), 1
        )
        self.assertEqual(andra.forst_oppnad, forsta.forst_oppnad)
        self.assertGreaterEqual(andra.senast_oppnad, forsta.senast_oppnad)

    def test_varje_oppning_loggas(self):
        oppna(self.remiss, self.lakare)
        oppna(self.remiss, self.lakare)
        self.assertEqual(
            Aktivitet.objects.filter(
                remiss=self.remiss, handelse=H.OPPNAD, anvandare=self.lakare
            ).count(),
            2,
        )

    def test_besvarad_remiss_andras_inte_av_oppning(self):
        self.remiss.status = S.BESVARAD
        self.remiss.save()
        oppna(self.remiss, self.lakare)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.BESVARAD)

class BesvaraAvvisaTest(RemissTestCase):
    def setUp(self):
        # En remiss till Retina som mottagaren har öppnat
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)
        oppna(self.remiss, self.lakare)

    def test_besvara_skapar_bedomning_och_status_besvarad(self):
        svar = besvara(self.remiss, self.lakare, "Kontroll om 3 månader.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.BESVARAD)
        self.assertEqual(svar.typ, Svar.Typ.BEDOMNING)
        self.assertEqual(svar.forfattare, self.lakare)
        self.assertEqual(svar.text, "Kontroll om 3 månader.")

    def test_avvisa_skapar_avvisning_och_status_avvisad(self):
        svar = avvisa(self.remiss, self.lakare, "Ska till primärvården först.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.AVVISAD)
        self.assertEqual(svar.typ, Svar.Typ.AVVISNING)

    def test_loggas_med_ratt_handelse_och_anvandare(self):
        besvara(self.remiss, self.lakare, "Svar")
        self.assertTrue(
            Aktivitet.objects.filter(
                remiss=self.remiss, handelse=H.BESVARAD, anvandare=self.lakare
            ).exists()
        )

    def test_kan_inte_besvara_innan_den_ar_oppnad(self):
        ny = skicka_remiss(self.skoterska, self.patient, self.retina)  # LEVERERAD
        with self.assertRaises(OgiltigStatus):
            besvara(ny, self.lakare, "Svar")

    def test_kan_inte_besvara_tva_ganger(self):
        besvara(self.remiss, self.lakare, "Första")
        with self.assertRaises(OgiltigStatus):
            besvara(self.remiss, self.lakare, "Andra")
        self.assertEqual(self.remiss.svar.count(), 1)

    def test_kan_inte_avvisa_besvarad_remiss(self):
        besvara(self.remiss, self.lakare, "Svar")
        with self.assertRaises(OgiltigStatus):
            avvisa(self.remiss, self.lakare, "Avvisning")

    def test_bara_mottagaren_far_svara(self):
        for obehorig in [self.skoterska, self.patientkonto, self.utomstaende]:
            with self.assertRaises(EjBehorig):
                besvara(self.remiss, obehorig, "Svar")
            with self.assertRaises(EjBehorig):
                avvisa(self.remiss, obehorig, "Avvisning")
        self.assertEqual(self.remiss.svar.count(), 0)

    def test_tom_text_ger_fel_och_inget_svar(self):
        for tom in ["", "   ", None]:
            with self.assertRaises(ValueError):
                avvisa(self.remiss, self.lakare, tom)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.OPPNAD)
        self.assertEqual(self.remiss.svar.count(), 0)