import datetime

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.models import Grupp, Organisation, User
from audit.models import Aktivitet

from .models import (
    Omnamnande,
    Oppning,
    Patient,
    Remiss,
    Remissmall,
    Svar,
    Tagg,
    Vidarebefordran,
)
from .services import (
    EjBehorig,
    OgiltigStatus,
    avvisa,
    begar_komplettering,
    besvara,
    kan_se,
    komplettera,
    omnamn,
    oppna,
    satt_pa_vantelista,
    satt_prioritet,
    skicka_patientremiss,
    skicka_remiss,
    skicka_utkast,
    spara_utkast,
    tilldela,
    uppdatera_utkast,
    vidarebefordra,
)

S = Remiss.Status
P = Remiss.Prioritet
H = Aktivitet.Handelse


class RemissTestCase(TestCase):
    """Gemensam testdata: en organisation med personal, grupper och en patient."""

    @classmethod
    def setUpTestData(cls):
        # Körs en gång för hela klassen. Varje test rullas tillbaka efteråt.
        cls.ogon = Organisation.objects.create(namn="Ögonkliniken")

        cls.lakare = User.objects.create_user(
            "199001011234", "x", yrkesroll="lakare", organisation=cls.ogon
        )
        cls.skoterska = User.objects.create_user(
            "199002021234", "x", yrkesroll="sjukskoterska", organisation=cls.ogon
        )
        cls.anna = User.objects.create_user(
            "199003031234", "x", yrkesroll="lakare", organisation=cls.ogon
        )
        cls.utomstaende = User.objects.create_user(
            "199004041234", "x", yrkesroll="lakare", organisation=cls.ogon
        )

        cls.patientkonto = User.objects.create_user("198001011111", "x")
        cls.patient = Patient.objects.create(
            personnummer="198001011111",
            fornamn="Pelle",
            efternamn="Patient",
            konto=cls.patientkonto,
        )

        cls.retina = Grupp.objects.create(namn="Retina", organisation=cls.ogon)
        cls.retina.medlemmar.add(cls.lakare)
        cls.tom = Grupp.objects.create(namn="Glaukom", organisation=cls.ogon)  # ingen medlem
        cls.hornhinna = Grupp.objects.create(namn="Hornhinna", organisation=cls.ogon)
        cls.hornhinna.medlemmar.add(cls.anna)
        cls.allman = Grupp.objects.create(
            namn="Allmän", organisation=cls.ogon, ar_allman=True
        )
        cls.allman.medlemmar.add(cls.skoterska)

        cls.katarakt = Tagg.objects.create(organisation=cls.ogon, namn="Katarakt")


class PatientTest(TestCase):
    def test_fodelsedatum_raknas_ut(self):
        p = Patient.objects.create(personnummer="20020715-1234", fornamn="A", efternamn="B")
        self.assertEqual(p.fodelsedatum, datetime.date(2002, 7, 15))

    def test_personnummer_sparas_med_bindestreck(self):
        p = Patient.objects.create(personnummer="200207151234", fornamn="A", efternamn="B")
        self.assertEqual(p.personnummer, "20020715-1234")

    def test_samordningsnummer(self):
        p = Patient.objects.create(personnummer="20020775-1234", fornamn="A", efternamn="B")
        self.assertEqual(p.fodelsedatum, datetime.date(2002, 7, 15))

    def test_ogiltigt_datum_ger_fel(self):
        with self.assertRaises(ValidationError):
            Patient.objects.create(personnummer="20021315-1234", fornamn="A", efternamn="B")

    def test_clean_visar_felet_vid_personnummer(self):
        p = Patient(personnummer="123", fornamn="A", efternamn="B")
        with self.assertRaises(ValidationError) as fel:
            p.full_clean()
        self.assertIn("personnummer", fel.exception.message_dict)


class UtkastTest(RemissTestCase):
    def test_spara_utkast_utan_mottagare(self):
        r = spara_utkast(self.skoterska, self.patient, anledning="Synnedsättning")
        self.assertEqual(r.status, S.UTKAST)
        self.assertIsNone(r.mottagare_grupp)
        self.assertIsNone(r.skickad)
        self.assertTrue(
            Aktivitet.objects.filter(remiss=r, handelse=H.UTKAST_SPARAT).exists()
        )

    def test_utkast_syns_bara_for_avsandaren(self):
        r = spara_utkast(self.skoterska, self.patient, mottagare_grupp=self.retina)
        self.assertTrue(kan_se(r, self.skoterska))
        for annan in [self.lakare, self.patientkonto, self.anna]:
            self.assertFalse(kan_se(r, annan))

    def test_uppdatera_och_skicka(self):
        r = spara_utkast(self.skoterska, self.patient)
        uppdatera_utkast(
            r, self.skoterska, mottagare_grupp=self.retina,
            symtombeskrivning="Dimsyn", taggar=[self.katarakt],
        )
        skicka_utkast(r, self.skoterska)
        r.refresh_from_db()
        self.assertEqual(r.status, S.LEVERERAD)
        self.assertEqual(r.symtombeskrivning, "Dimsyn")
        self.assertIsNotNone(r.skickad)
        self.assertEqual(list(r.taggar.all()), [self.katarakt])

    def test_kan_inte_skicka_utan_grupp(self):
        r = spara_utkast(self.skoterska, self.patient)
        with self.assertRaises(ValueError):
            skicka_utkast(r, self.skoterska)
        r.refresh_from_db()
        self.assertEqual(r.status, S.UTKAST)

    def test_bara_avsandaren_far_andra_eller_skicka(self):
        r = spara_utkast(self.skoterska, self.patient, mottagare_grupp=self.retina)
        with self.assertRaises(EjBehorig):
            uppdatera_utkast(r, self.lakare, anledning="Ändrad")
        with self.assertRaises(EjBehorig):
            skicka_utkast(r, self.lakare)

    def test_skickad_remiss_ar_inget_utkast_langre(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        with self.assertRaises(OgiltigStatus):
            uppdatera_utkast(r, self.skoterska, anledning="Ändrad")
        with self.assertRaises(OgiltigStatus):
            skicka_utkast(r, self.skoterska)

    def test_okant_falt_ger_fel(self):
        with self.assertRaises(ValueError):
            spara_utkast(self.skoterska, self.patient, status=S.BESVARAD)

    def test_databasen_stoppar_skickad_remiss_utan_grupp(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Remiss.objects.create(
                patient=self.patient, avsandare=self.skoterska, status=S.SKICKAD
            )


class SkickaRemissTest(RemissTestCase):
    def test_till_grupp_med_medlemmar_blir_levererad(self):
        r = skicka_remiss(
            self.skoterska, self.patient, self.retina,
            anledning="Synnedsättning", symtombeskrivning="Dimsyn höger öga",
        )
        self.assertEqual(r.status, S.LEVERERAD)
        self.assertIsNotNone(r.levererad)
        self.assertEqual(r.remisstyp, Remiss.Remisstyp.NYBESOK)
        self.assertIsNone(r.handlaggare)

    def test_till_obevakad_grupp_stannar_som_skickad(self):
        r = skicka_remiss(self.skoterska, self.patient, self.tom)
        self.assertEqual(r.status, S.SKICKAD)
        self.assertIsNone(r.levererad)

    def test_obevakad_grupp_med_omdirigering_blir_levererad(self):
        self.tom.omdirigera_till = self.anna
        self.tom.save()
        r = skicka_remiss(self.skoterska, self.patient, self.tom)
        self.assertEqual(r.status, S.LEVERERAD)
        self.assertEqual(r.mottagare_grupp, self.tom)  # remissen flyttas inte

    def test_inaktiv_grupp_tar_inte_emot(self):
        self.retina.ar_aktiv = False
        self.retina.save()
        with self.assertRaises(ValueError):
            skicka_remiss(self.skoterska, self.patient, self.retina)
        self.assertEqual(Remiss.objects.count(), 0)

    def test_prioritet_saknas_tills_mottagaren_satter_den(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina, taggar=[self.katarakt])
        self.assertEqual(r.prioritet, "")
        self.assertEqual(r.prioritet_text, "Saknar prio")
        self.assertEqual(list(r.taggar.all()), [self.katarakt])

    def test_remissnummer(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        self.assertEqual(r.remissnummer, f"REM-{r.skapad.year}-{r.pk:05d}")

    def test_loggar_skickad_och_levererad(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        handelser = list(
            Aktivitet.objects.filter(remiss=r).order_by("id").values_list("handelse", flat=True)
        )
        self.assertEqual(handelser, [H.REMISS_SKICKAD, H.LEVERERAD])
        leverans = Aktivitet.objects.get(remiss=r, handelse=H.LEVERERAD)
        self.assertIsNone(leverans.anvandare)  # systemet levererade
        self.assertEqual(leverans.organisation, self.ogon)
        self.assertEqual(leverans.grupp, self.retina)

    def test_patient_far_inte_anvanda_personalfunktionen(self):
        with self.assertRaises(EjBehorig):
            skicka_remiss(self.patientkonto, self.patient, self.retina)
        self.assertEqual(Remiss.objects.count(), 0)

    def test_avsandargrupp_kraver_medlemskap(self):
        with self.assertRaises(EjBehorig):
            skicka_remiss(
                self.skoterska, self.patient, self.hornhinna, avsandare_grupp=self.retina
            )


class RemissmallTest(RemissTestCase):
    def setUp(self):
        self.mall = Remissmall.objects.create(
            organisation=self.ogon,
            namn="Katarakt nybesök",
            falt=[{"namn": "visus", "etikett": "Visus", "typ": "text"}],
        )

    def test_mall_och_svar_sparas(self):
        r = skicka_remiss(
            self.skoterska, self.patient, self.retina,
            mall=self.mall, mall_data={"visus": "0,5"},
        )
        self.assertEqual(r.mall, self.mall)
        self.assertEqual(r.mall_data, {"visus": "0,5"})
        self.assertEqual(self.mall.faltnamn, {"visus"})

    def test_mall_fran_annan_organisation_ger_fel(self):
        vc = Organisation.objects.create(namn="Vårdcentralen")
        annan = Remissmall.objects.create(organisation=vc, namn="Annan")
        with self.assertRaises(ValueError):
            skicka_remiss(self.skoterska, self.patient, self.retina, mall=annan)

    def test_inaktiv_mall_ger_fel(self):
        self.mall.ar_aktiv = False
        self.mall.save()
        with self.assertRaises(ValueError):
            skicka_remiss(self.skoterska, self.patient, self.retina, mall=self.mall)


class SkickaPatientremissTest(RemissTestCase):
    def test_hamnar_i_allman_grupp(self):
        r = skicka_patientremiss(self.patientkonto, self.ogon, "Ont i ögat")
        self.assertEqual(r.mottagare_grupp, self.allman)
        self.assertEqual(r.patient, self.patient)
        self.assertEqual(r.symtombeskrivning, "Ont i ögat")
        self.assertTrue(r.fran_patient)
        self.assertEqual(r.status, S.LEVERERAD)

    def test_inga_taggar_och_ingen_prioritet(self):
        r = skicka_patientremiss(self.patientkonto, self.ogon, "Ont i ögat")
        self.assertEqual(r.taggar.count(), 0)
        self.assertEqual(r.prioritet, "")

    def test_konto_utan_patient_far_inte_skicka(self):
        with self.assertRaises(EjBehorig):
            skicka_patientremiss(self.lakare, self.ogon, "Hej")

    def test_organisation_utan_allman_grupp_ger_fel(self):
        annan = Organisation.objects.create(namn="Vårdcentralen")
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


class TilldelaTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)
        self.kollega = User.objects.create_user(
            "199006061234", "x", yrkesroll="lakare", organisation=self.ogon
        )
        self.retina.medlemmar.add(self.kollega)

    def test_ta_arendet_sjalv(self):
        tilldela(self.remiss, self.lakare, self.lakare)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.handlaggare, self.lakare)
        self.assertTrue(
            Aktivitet.objects.filter(remiss=self.remiss, handelse=H.TILLDELAD).exists()
        )

    def test_tilldela_kollega_i_gruppen_och_ta_bort(self):
        tilldela(self.remiss, self.lakare, self.kollega)
        self.assertEqual(self.remiss.handlaggare, self.kollega)
        tilldela(self.remiss, self.lakare, None)
        self.remiss.refresh_from_db()
        self.assertIsNone(self.remiss.handlaggare)

    def test_handlaggaren_maste_vara_med_i_gruppen(self):
        with self.assertRaises(ValueError):
            tilldela(self.remiss, self.lakare, self.anna)

    def test_bara_gruppen_far_tilldela(self):
        with self.assertRaises(EjBehorig):
            tilldela(self.remiss, self.skoterska, self.lakare)

    def test_inte_pa_avslutad_remiss(self):
        oppna(self.remiss, self.lakare)
        besvara(self.remiss, self.lakare, "Svar")
        with self.assertRaises(OgiltigStatus):
            tilldela(self.remiss, self.lakare, self.lakare)


class PrioritetTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)

    def test_mottagaren_satter_prio(self):
        satt_prioritet(self.remiss, self.lakare, P.PRIO_1)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.prioritet, "1")
        self.assertEqual(self.remiss.prioritet_text, "Prio 1")
        rad = Aktivitet.objects.get(remiss=self.remiss, handelse=H.PRIORITET_SATT)
        self.assertEqual(rad.beskrivning, "Prio 1")

    def test_kan_tas_bort_igen(self):
        satt_prioritet(self.remiss, self.lakare, P.PRIO_2)
        satt_prioritet(self.remiss, self.lakare, "")
        self.assertEqual(self.remiss.prioritet_text, "Saknar prio")

    def test_avsandaren_far_inte_satta_prio(self):
        with self.assertRaises(EjBehorig):
            satt_prioritet(self.remiss, self.skoterska, P.PRIO_1)

    def test_okand_prio_ger_fel(self):
        with self.assertRaises(ValueError):
            satt_prioritet(self.remiss, self.lakare, "akut")


class VantelistaTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)
        oppna(self.remiss, self.lakare)

    def test_satt_pa_vantelista_och_besvara_sedan(self):
        satt_pa_vantelista(self.remiss, self.lakare, "Tid om ca 6 veckor")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.VANTELISTA)
        rad = Aktivitet.objects.get(remiss=self.remiss, handelse=H.VANTELISTA)
        self.assertEqual(rad.beskrivning, "Tid om ca 6 veckor")

        besvara(self.remiss, self.lakare, "Patienten undersökt.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.BESVARAD)

    def test_maste_vara_oppnad(self):
        ny = skicka_remiss(self.skoterska, self.patient, self.retina)  # LEVERERAD
        with self.assertRaises(OgiltigStatus):
            satt_pa_vantelista(ny, self.lakare)

    def test_bara_mottagaren(self):
        with self.assertRaises(EjBehorig):
            satt_pa_vantelista(self.remiss, self.skoterska)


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

    def test_handlaggare_utanfor_gruppen_far_svara(self):
        # T.ex. om handläggaren senare lämnar gruppen
        self.remiss.handlaggare = self.anna
        self.remiss.save()
        besvara(self.remiss, self.anna, "Svar")

    def test_tom_text_ger_fel_och_inget_svar(self):
        for tom in ["", "   ", None]:
            with self.assertRaises(ValueError):
                avvisa(self.remiss, self.lakare, tom)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.OPPNAD)
        self.assertEqual(self.remiss.svar.count(), 0)


class KompletteringTest(RemissTestCase):
    def setUp(self):
        # Sjuksköterskan skickar från Allmän-gruppen (hennes avdelning)
        # till Retina, där läkaren öppnar remissen.
        self.remiss = skicka_remiss(
            self.skoterska, self.patient, self.retina, avsandare_grupp=self.allman
        )
        oppna(self.remiss, self.lakare)
        self.kollega = User.objects.create_user(
            "199005051234", "x", yrkesroll="sjukskoterska", organisation=self.ogon
        )
        self.allman.medlemmar.add(self.kollega)  # samma grupp som avsändaren

    # --- begar_komplettering ---

    def test_begar_komplettering_satter_status_och_skapar_svar(self):
        svar = begar_komplettering(self.remiss, self.lakare, "Bifoga synfältsundersökning.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.KOMPLETTERING)
        self.assertEqual(svar.typ, Svar.Typ.BEGARAN_KOMPLETTERING)
        self.assertTrue(
            Aktivitet.objects.filter(
                remiss=self.remiss, handelse=H.KOMPLETTERING_BEGARD, anvandare=self.lakare
            ).exists()
        )

    def test_bara_mottagaren_kan_begara_komplettering(self):
        with self.assertRaises(EjBehorig):
            begar_komplettering(self.remiss, self.skoterska, "Text")

    def test_kan_inte_begara_komplettering_pa_besvarad_remiss(self):
        besvara(self.remiss, self.lakare, "Svar")
        with self.assertRaises(OgiltigStatus):
            begar_komplettering(self.remiss, self.lakare, "Text")

    def test_avsandarens_grupp_kan_se_begaran(self):
        begar_komplettering(self.remiss, self.lakare, "Text")
        self.assertTrue(kan_se(self.remiss, self.kollega))

    # --- komplettera ---

    def test_avsandaren_kompletterar_och_remissen_levereras_igen(self):
        forsta_leverans = self.remiss.levererad
        begar_komplettering(self.remiss, self.lakare, "Bifoga synfält.")
        svar = komplettera(self.remiss, self.skoterska, "Synfält bifogat.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.LEVERERAD)
        self.assertGreater(self.remiss.levererad, forsta_leverans)
        self.assertEqual(svar.typ, Svar.Typ.KOMPLETTERING)
        self.assertEqual(svar.forfattare, self.skoterska)

    def test_kollega_i_avsandarens_grupp_kan_komplettera(self):
        begar_komplettering(self.remiss, self.lakare, "Text")
        komplettera(self.remiss, self.kollega, "Komplettering")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.LEVERERAD)

    def test_mottagaren_och_utomstaende_kan_inte_komplettera(self):
        begar_komplettering(self.remiss, self.lakare, "Text")
        for obehorig in [self.lakare, self.utomstaende]:
            with self.assertRaises(EjBehorig):
                komplettera(self.remiss, obehorig, "Komplettering")

    def test_kan_inte_komplettera_utan_begaran(self):
        with self.assertRaises(OgiltigStatus):
            komplettera(self.remiss, self.skoterska, "Komplettering")

    def test_tom_komplettering_ger_fel(self):
        begar_komplettering(self.remiss, self.lakare, "Text")
        with self.assertRaises(ValueError):
            komplettera(self.remiss, self.skoterska, "  ")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.KOMPLETTERING)

    def test_loggar_kompletterad_och_levererad(self):
        begar_komplettering(self.remiss, self.lakare, "Text")
        komplettera(self.remiss, self.skoterska, "Komplettering")
        senaste = list(
            Aktivitet.objects.filter(remiss=self.remiss)
            .order_by("-id")
            .values_list("handelse", flat=True)[:2]
        )
        self.assertEqual(senaste, [H.LEVERERAD, H.KOMPLETTERAD])

    def test_mottagaren_ser_kompletteringen_som_olast(self):
        begar_komplettering(self.remiss, self.lakare, "Text")
        komplettera(self.remiss, self.skoterska, "Komplettering")
        self.remiss.refresh_from_db()
        oppning = Oppning.objects.get(remiss=self.remiss, anvandare=self.lakare)
        self.assertLess(oppning.senast_oppnad, self.remiss.levererad)  # = oläst

    def test_hela_flodet_slutar_med_bedomning(self):
        begar_komplettering(self.remiss, self.lakare, "Bifoga synfält.")
        komplettera(self.remiss, self.skoterska, "Synfält bifogat.")
        oppna(self.remiss, self.lakare)
        besvara(self.remiss, self.lakare, "Glaukomutredning, återbesök om 2 v.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.BESVARAD)
        self.assertEqual(
            list(self.remiss.svar.values_list("typ", flat=True)),
            [Svar.Typ.BEGARAN_KOMPLETTERING, Svar.Typ.KOMPLETTERING, Svar.Typ.BEDOMNING],
        )


class VidarebefordraTest(RemissTestCase):
    def setUp(self):
        # En remiss till Retina som läkaren har öppnat och tagit
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)
        oppna(self.remiss, self.lakare)
        tilldela(self.remiss, self.lakare, self.lakare)

    def test_till_annan_grupp(self):
        flytt = vidarebefordra(self.remiss, self.lakare, self.hornhinna, "Fel grupp.")
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.mottagare_grupp, self.hornhinna)
        self.assertEqual(self.remiss.status, S.LEVERERAD)
        self.assertEqual(flytt.fran_grupp, self.retina)
        self.assertEqual(flytt.till_grupp, self.hornhinna)
        self.assertEqual(flytt.utford_av, self.lakare)
        self.assertEqual(flytt.meddelande, "Fel grupp.")

    def test_handlaggaren_tas_bort(self):
        vidarebefordra(self.remiss, self.lakare, self.hornhinna)
        self.remiss.refresh_from_db()
        self.assertIsNone(self.remiss.handlaggare)

    def test_nya_gruppen_ser_den_som_ny(self):
        vidarebefordra(self.remiss, self.lakare, self.hornhinna)
        self.assertFalse(Oppning.objects.filter(remiss=self.remiss, anvandare=self.anna).exists())
        oppna(self.remiss, self.anna)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.OPPNAD)

    def test_gamla_gruppen_kan_inte_langre_se_den(self):
        vidarebefordra(self.remiss, self.lakare, self.hornhinna)
        self.remiss.refresh_from_db()
        self.assertFalse(kan_se(self.remiss, self.lakare))

    def test_kan_vidarebefordras_flera_ganger(self):
        vidarebefordra(self.remiss, self.lakare, self.hornhinna)
        oppna(self.remiss, self.anna)
        vidarebefordra(self.remiss, self.anna, self.allman)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.mottagare_grupp, self.allman)
        self.assertEqual(self.remiss.vidarebefordringar.count(), 2)

    def test_fran_vantelistan(self):
        satt_pa_vantelista(self.remiss, self.lakare)
        vidarebefordra(self.remiss, self.lakare, self.hornhinna)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.LEVERERAD)

    def test_till_obevakad_grupp_stannar_som_skickad(self):
        vidarebefordra(self.remiss, self.lakare, self.tom)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.SKICKAD)

    def test_inte_till_inaktiv_grupp(self):
        self.hornhinna.ar_aktiv = False
        self.hornhinna.save()
        with self.assertRaises(ValueError):
            vidarebefordra(self.remiss, self.lakare, self.hornhinna)

    def test_bara_mottagaren_far_vidarebefordra(self):
        for obehorig in [self.skoterska, self.patientkonto, self.utomstaende]:
            with self.assertRaises(EjBehorig):
                vidarebefordra(self.remiss, obehorig, self.hornhinna)
        self.assertEqual(Vidarebefordran.objects.count(), 0)

    def test_maste_vara_oppnad(self):
        ny = skicka_remiss(self.skoterska, self.patient, self.retina)  # LEVERERAD
        with self.assertRaises(OgiltigStatus):
            vidarebefordra(ny, self.lakare, self.hornhinna)

    def test_kan_inte_vidarebefordra_besvarad_remiss(self):
        besvara(self.remiss, self.lakare, "Svar")
        with self.assertRaises(OgiltigStatus):
            vidarebefordra(self.remiss, self.lakare, self.hornhinna)

    def test_inte_till_samma_grupp(self):
        with self.assertRaises(ValueError):
            vidarebefordra(self.remiss, self.lakare, self.retina)

    def test_loggar_vidarebefordrad_och_levererad(self):
        vidarebefordra(self.remiss, self.lakare, self.hornhinna)
        senaste = list(
            Aktivitet.objects.filter(remiss=self.remiss)
            .order_by("-id")
            .values_list("handelse", flat=True)[:2]
        )
        self.assertEqual(senaste, [H.LEVERERAD, H.VIDAREBEFORDRAD])
        logg = Aktivitet.objects.get(remiss=self.remiss, handelse=H.VIDAREBEFORDRAD)
        self.assertEqual(logg.anvandare, self.lakare)
        self.assertEqual(logg.grupp, self.retina)  # loggad innan flytten


class OmnamnTest(RemissTestCase):
    def setUp(self):
        # En remiss till Retina som läkaren har öppnat
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)
        oppna(self.remiss, self.lakare)

    def test_skapar_omnamnande_och_loggar(self):
        omn = omnamn(self.remiss, self.lakare, self.anna, "Detta är din patient")
        self.assertEqual(omn.fran, self.lakare)
        self.assertEqual(omn.till, self.anna)
        self.assertEqual(omn.meddelande, "Detta är din patient")
        self.assertFalse(omn.last)
        self.assertTrue(
            Aktivitet.objects.filter(
                remiss=self.remiss, handelse=H.OMNAMND, anvandare=self.lakare
            ).exists()
        )

    def test_status_och_grupp_andras_inte(self):
        omnamn(self.remiss, self.lakare, self.anna)
        self.remiss.refresh_from_db()
        self.assertEqual(self.remiss.status, S.OPPNAD)
        self.assertEqual(self.remiss.mottagare_grupp, self.retina)

    def test_taggad_kollega_kan_se_och_oppna(self):
        self.assertFalse(kan_se(self.remiss, self.anna))
        omnamn(self.remiss, self.lakare, self.anna)
        self.assertTrue(kan_se(self.remiss, self.anna))
        oppna(self.remiss, self.anna)  # ska inte ge EjBehorig

    def test_taggad_kollega_kan_inte_svara(self):
        omnamn(self.remiss, self.lakare, self.anna)
        with self.assertRaises(EjBehorig):
            besvara(self.remiss, self.anna, "Svar")

    def test_oppna_markerar_omnamnandet_som_last(self):
        omn = omnamn(self.remiss, self.lakare, self.anna)
        oppna(self.remiss, self.anna)
        omn.refresh_from_db()
        self.assertTrue(omn.last)

    def test_taggad_kollega_som_oppnar_andrar_inte_status(self):
        ny = skicka_remiss(self.skoterska, self.patient, self.retina)  # LEVERERAD
        omnamn(ny, self.skoterska, self.anna)  # avsändaren taggar
        oppna(ny, self.anna)
        ny.refresh_from_db()
        self.assertEqual(ny.status, S.LEVERERAD)

    def test_fungerar_pa_besvarad_remiss(self):
        besvara(self.remiss, self.lakare, "Svar")
        omnamn(self.remiss, self.lakare, self.anna, "Kolla gärna på detta")
        self.assertEqual(self.remiss.omnamnanden.count(), 1)

    def test_inte_pa_utkast(self):
        utk = spara_utkast(self.skoterska, self.patient)
        with self.assertRaises(OgiltigStatus):
            omnamn(utk, self.skoterska, self.anna)

    def test_patient_och_utomstaende_kan_inte_tagga(self):
        for obehorig in [self.patientkonto, self.utomstaende]:
            with self.assertRaises(EjBehorig):
                omnamn(self.remiss, obehorig, self.anna)
        self.assertEqual(Omnamnande.objects.count(), 0)

    def test_kan_inte_tagga_patient_inaktiv_eller_sig_sjalv(self):
        self.anna.is_active = False
        self.anna.save()
        for fel in [self.patientkonto, self.anna, self.lakare]:
            with self.assertRaises(ValueError):
                omnamn(self.remiss, self.lakare, fel)
        self.assertEqual(Omnamnande.objects.count(), 0)
