import datetime

from django.utils import timezone

from accounts.models import Inkorg, User

from .models import Remiss
from .queries import (
    att_komplettera,
    bradska,
    delad_inkorg,
    filtrera,
    mina_inkorgar,
    mina_omnamnanden,
    patientens_remisser,
    personlig_inkorg,
    skickade,
)
from .services import (
    EjBehorig,
    begar_komplettering,
    besvara,
    komplettera,
    omnamn,
    oppna,
    skicka_patientremiss,
    skicka_remiss,
)
from .tests import RemissTestCase

S = Remiss.Status
P = Remiss.Prioritet


class InkorgarTest(RemissTestCase):
    def test_personlig_inkorg_visar_bara_mina(self):
        till_mig = skicka_remiss(self.skoterska, self.patient, self.lakare)
        skicka_remiss(self.skoterska, self.patient, self.anna)
        skicka_remiss(self.skoterska, self.patient, self.retina)
        self.assertEqual(list(personlig_inkorg(self.lakare)), [till_mig])

    def test_avslutade_doljs_som_standard(self):
        r = skicka_remiss(self.skoterska, self.patient, self.lakare)
        oppna(r, self.lakare)
        besvara(r, self.lakare, "Svar")
        self.assertEqual(list(personlig_inkorg(self.lakare)), [])
        self.assertEqual(list(personlig_inkorg(self.lakare, bara_aktiva=False)), [r])

    def test_delad_inkorg_for_medlem(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        self.assertEqual(list(delad_inkorg(self.retina, self.lakare)), [r])

    def test_delad_inkorg_nekas_for_icke_medlem(self):
        with self.assertRaises(EjBehorig):
            delad_inkorg(self.retina, self.anna)

    def test_omdirigerad_person_ser_inkorgen(self):
        self.tom.omdirigera_till = self.anna
        self.tom.save()
        r = skicka_remiss(self.skoterska, self.patient, self.tom)
        self.assertIn(self.tom, mina_inkorgar(self.anna))
        self.assertEqual(list(delad_inkorg(self.tom, self.anna)), [r])

    def test_mina_inkorgar(self):
        self.assertEqual(list(mina_inkorgar(self.lakare)), [self.retina])
        self.assertEqual(list(mina_inkorgar(self.utomstaende)), [])

    def test_mest_bradskande_forst(self):
        normal = skicka_remiss(self.skoterska, self.patient, self.lakare)
        akut = skicka_remiss(
            self.skoterska, self.patient, self.lakare, prioritet=P.AKUT
        )  # skapad senare, men ska ses först
        self.assertEqual(list(personlig_inkorg(self.lakare)), [akut, normal])

    def test_frist_raknas_fran_prioritet(self):
        r = skicka_remiss(self.skoterska, self.patient, self.lakare, prioritet=P.HOG)
        rad = personlig_inkorg(self.lakare).get(pk=r.pk)
        self.assertEqual(rad.frist, r.skapad + datetime.timedelta(weeks=1))


class OlastTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(
            self.skoterska, self.patient, self.retina, avsandare_inkorg=self.allman
        )

    def olast(self, anvandare=None):
        anvandare = anvandare or self.lakare
        return delad_inkorg(self.retina, anvandare).get(pk=self.remiss.pk).olast

    def test_ny_remiss_ar_olast(self):
        self.assertTrue(self.olast())

    def test_oppnad_ar_last(self):
        oppna(self.remiss, self.lakare)
        self.assertFalse(self.olast())

    def test_olast_per_person(self):
        kollega = User.objects.create_user(
            "199006061234", "x", yrkesroll="lakare", verksamhet=self.ogon
        )
        self.retina.medlemmar.add(kollega)
        oppna(self.remiss, self.lakare)
        self.assertFalse(self.olast(self.lakare))
        self.assertTrue(self.olast(kollega))

    def test_olast_igen_efter_komplettering(self):
        oppna(self.remiss, self.lakare)
        begar_komplettering(self.remiss, self.lakare, "Bifoga synfält")
        komplettera(self.remiss, self.skoterska, "Bifogat")
        self.assertTrue(self.olast())


class AvsandarensSidaTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(
            self.skoterska, self.patient, self.retina, avsandare_inkorg=self.allman
        )
        oppna(self.remiss, self.lakare)

    def test_skickade_visar_mina_remisser(self):
        skicka_remiss(self.lakare, self.patient, self.anna)  # någon annans
        self.assertEqual(list(skickade(self.skoterska)), [self.remiss])

    def test_nytt_svar_markeras_tills_avsandaren_tittat(self):
        self.assertFalse(skickade(self.skoterska).get().nytt_svar)
        besvara(self.remiss, self.lakare, "Bedömning")
        self.assertTrue(skickade(self.skoterska).get().nytt_svar)
        oppna(self.remiss, self.skoterska)
        self.assertFalse(skickade(self.skoterska).get().nytt_svar)

    def test_att_komplettera_for_avsandare_och_avdelning(self):
        kollega = User.objects.create_user(
            "199007071234", "x", yrkesroll="sjukskoterska", verksamhet=self.ogon
        )
        self.allman.medlemmar.add(kollega)
        self.assertEqual(list(att_komplettera(self.skoterska)), [])
        begar_komplettering(self.remiss, self.lakare, "Bifoga synfält")
        self.assertEqual(list(att_komplettera(self.skoterska)), [self.remiss])
        self.assertEqual(list(att_komplettera(kollega)), [self.remiss])
        self.assertEqual(list(att_komplettera(self.lakare)), [])

    def test_forsvinner_fran_att_komplettera_nar_kompletterad(self):
        begar_komplettering(self.remiss, self.lakare, "Bifoga synfält")
        komplettera(self.remiss, self.skoterska, "Bifogat")
        self.assertEqual(list(att_komplettera(self.skoterska)), [])


class OvrigtTest(RemissTestCase):
    def test_filtrera_pa_tagg_och_prioritet(self):
        med_tagg = skicka_remiss(
            self.skoterska, self.patient, self.lakare, taggar=[self.katarakt]
        )
        akut = skicka_remiss(self.skoterska, self.patient, self.lakare, prioritet=P.AKUT)
        lista = personlig_inkorg(self.lakare)
        self.assertEqual(list(filtrera(lista, taggar=[self.katarakt])), [med_tagg])
        self.assertEqual(list(filtrera(lista, prioritet=P.AKUT)), [akut])
        self.assertEqual(len(filtrera(lista)), 2)  # inga filter = allt

    def test_mina_omnamnanden(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        omnamn(r, self.lakare, self.anna, "Din patient")
        self.assertEqual(mina_omnamnanden(self.anna).count(), 1)
        oppna(r, self.anna)
        self.assertEqual(mina_omnamnanden(self.anna, bara_olasta=True).count(), 0)
        self.assertEqual(mina_omnamnanden(self.anna).count(), 1)

    def test_patienten_ser_alla_remisser_om_sig(self):
        fran_personal = skicka_remiss(self.skoterska, self.patient, self.retina)
        egen = skicka_patientremiss(self.patientkonto, self.ogon, "Ont i ögat")
        self.assertEqual(
            set(patientens_remisser(self.patientkonto)), {fran_personal, egen}
        )
        self.assertEqual(list(patientens_remisser(self.lakare)), [])


class BradskaTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.lakare)  # NORMAL, 30 dagar

    def test_ny_remiss_ar_i_tid(self):
        self.assertEqual(bradska(self.remiss), "i_tid")

    def test_snart(self):
        nu = self.remiss.skapad + datetime.timedelta(days=25)  # 5 av 30 dagar kvar
        self.assertEqual(bradska(self.remiss, nu), "snart")

    def test_forsenad(self):
        nu = self.remiss.skapad + datetime.timedelta(days=31)
        self.assertEqual(bradska(self.remiss, nu), "forsenad")

    def test_avslutad_har_ingen_bradska(self):
        oppna(self.remiss, self.lakare)
        besvara(self.remiss, self.lakare, "Svar")
        self.assertIsNone(bradska(self.remiss, timezone.now() + datetime.timedelta(days=99)))
