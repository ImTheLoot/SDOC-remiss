import datetime

from django.utils import timezone

from accounts.models import User

from .models import Remiss
from .queries import (
    antal_per_flik,
    att_komplettera,
    bradska,
    filtrera,
    mina_arenden,
    mina_grupper,
    mina_omnamnanden,
    patientens_remisser,
    remisskorg,
    skickade,
    sortera,
    utkast,
)
from .services import (
    EjBehorig,
    avvisa,
    begar_komplettering,
    besvara,
    komplettera,
    omnamn,
    oppna,
    satt_pa_vantelista,
    satt_prioritet,
    skicka_patientremiss,
    skicka_remiss,
    spara_utkast,
    tilldela,
)
from .tests import RemissTestCase

S = Remiss.Status
P = Remiss.Prioritet


class RemisskorgTest(RemissTestCase):
    def skicka(self, grupp=None, **falt):
        return skicka_remiss(self.skoterska, self.patient, grupp or self.retina, **falt)

    def test_visar_bara_gruppens_remisser(self):
        min = self.skicka()
        self.skicka(self.hornhinna)
        self.assertEqual(list(remisskorg(self.retina, self.lakare)), [min])

    def test_icke_medlem_nekas(self):
        with self.assertRaises(EjBehorig):
            remisskorg(self.retina, self.anna)

    def test_omdirigerad_person_ser_gruppen(self):
        self.tom.omdirigera_till = self.anna
        self.tom.save()
        r = self.skicka(self.tom)
        self.assertIn(self.tom, mina_grupper(self.anna))
        self.assertEqual(list(remisskorg(self.tom, self.anna)), [r])

    def test_mina_grupper(self):
        self.assertEqual(list(mina_grupper(self.lakare)), [self.retina])
        self.assertEqual(list(mina_grupper(self.utomstaende)), [])

    def test_flikarna(self):
        inkommen = self.skicka()
        pagaende = self.skicka()
        vantande = self.skicka()
        besvarad = self.skicka()
        avvisad = self.skicka()
        for r in [pagaende, vantande, besvarad, avvisad]:
            oppna(r, self.lakare)
        begar_komplettering(pagaende, self.lakare, "Mer info")
        satt_pa_vantelista(vantande, self.lakare)
        besvara(besvarad, self.lakare, "Svar")
        avvisa(avvisad, self.lakare, "Nej")

        def flik(namn):
            return set(remisskorg(self.retina, self.lakare, namn))

        self.assertEqual(flik("inkomna"), {inkommen})
        self.assertEqual(flik("pagaende"), {pagaende})
        self.assertEqual(flik("vantelista"), {vantande})
        self.assertEqual(flik("besvarade"), {besvarad, avvisad})
        self.assertEqual(
            antal_per_flik(self.retina, self.lakare),
            {"inkomna": 1, "pagaende": 1, "vantelista": 1, "besvarade": 2},
        )

    def test_okand_flik_ger_fel(self):
        with self.assertRaises(ValueError):
            remisskorg(self.retina, self.lakare, "papperskorg")

    def test_utkast_syns_inte_i_korgen(self):
        spara_utkast(self.skoterska, self.patient, mottagare_grupp=self.retina)
        self.assertEqual(list(remisskorg(self.retina, self.lakare)), [])

    def test_mest_bradskande_forst(self):
        saknar = self.skicka()  # 14 dagar
        prio3 = self.skicka()
        prio1 = self.skicka()
        satt_prioritet(prio3, self.lakare, P.PRIO_3)  # 90 dagar
        satt_prioritet(prio1, self.lakare, P.PRIO_1)  # 7 dagar
        self.assertEqual(list(remisskorg(self.retina, self.lakare)), [prio1, saknar, prio3])

    def test_frist_raknas_fran_prioritet(self):
        r = self.skicka()
        satt_prioritet(r, self.lakare, P.PRIO_2)
        rad = remisskorg(self.retina, self.lakare).get(pk=r.pk)
        self.assertEqual(rad.frist, r.skickad + datetime.timedelta(days=30))


class FiltreraTest(RemissTestCase):
    def setUp(self):
        self.kollega = User.objects.create_user(
            "199006061234", "x", yrkesroll="lakare", organisation=self.ogon
        )
        self.retina.medlemmar.add(self.kollega)
        self.mitt = skicka_remiss(
            self.skoterska, self.patient, self.retina, taggar=[self.katarakt],
            anledning="Misstänkt katarakt",
        )
        self.kollegans = skicka_remiss(self.skoterska, self.patient, self.retina)
        self.otilldelad = skicka_remiss(self.skoterska, self.patient, self.retina)
        tilldela(self.mitt, self.lakare, self.lakare)
        tilldela(self.kollegans, self.lakare, self.kollega)
        satt_prioritet(self.mitt, self.lakare, P.PRIO_1)
        self.korg = remisskorg(self.retina, self.lakare)

    def test_handlaggare(self):
        self.assertEqual(list(filtrera(self.korg, self.lakare, handlaggare="mina")), [self.mitt])
        self.assertEqual(
            list(filtrera(self.korg, self.lakare, handlaggare="otilldelade")), [self.otilldelad]
        )
        self.assertEqual(len(filtrera(self.korg, self.lakare)), 3)  # Alla

    def test_prioritet(self):
        self.assertEqual(list(filtrera(self.korg, prioritet="1")), [self.mitt])
        self.assertEqual(
            set(filtrera(self.korg, prioritet="saknar")), {self.kollegans, self.otilldelad}
        )

    def test_dagar(self):
        Remiss.objects.filter(pk=self.otilldelad.pk).update(
            skickad=timezone.now() - datetime.timedelta(days=40)
        )
        self.assertEqual(len(filtrera(self.korg, dagar=30)), 2)
        self.assertEqual(len(filtrera(self.korg, dagar=90)), 3)

    def test_sok(self):
        self.assertEqual(list(filtrera(self.korg, sok="katarakt")), [self.mitt])
        self.assertEqual(list(filtrera(self.korg, sok=self.mitt.remissnummer)), [self.mitt])
        self.assertEqual(len(filtrera(self.korg, sok="Pelle")), 3)

    def test_taggar(self):
        self.assertEqual(list(filtrera(self.korg, taggar=[self.katarakt])), [self.mitt])

    def test_sortering(self):
        self.assertEqual(
            list(sortera(self.korg, "nyast")), [self.otilldelad, self.kollegans, self.mitt]
        )
        self.assertEqual(sortera(self.korg, "prioritet").first(), self.mitt)

    def test_mina_arenden(self):
        self.assertEqual(list(mina_arenden(self.lakare)), [self.mitt])
        besvara_efter_oppning = self.mitt
        oppna(besvara_efter_oppning, self.lakare)
        besvara(besvara_efter_oppning, self.lakare, "Svar")
        self.assertEqual(list(mina_arenden(self.lakare)), [])
        self.assertEqual(list(mina_arenden(self.lakare, bara_aktiva=False)), [self.mitt])


class OlastTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(
            self.skoterska, self.patient, self.retina, avsandare_grupp=self.allman
        )

    def olast(self, anvandare=None):
        anvandare = anvandare or self.lakare
        return remisskorg(self.retina, anvandare, "inkomna").get(pk=self.remiss.pk).olast

    def test_ny_remiss_ar_olast(self):
        self.assertTrue(self.olast())

    def test_oppnad_ar_last(self):
        oppna(self.remiss, self.lakare)
        self.assertFalse(self.olast())

    def test_olast_per_person(self):
        kollega = User.objects.create_user(
            "199006061234", "x", yrkesroll="lakare", organisation=self.ogon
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
            self.skoterska, self.patient, self.retina, avsandare_grupp=self.allman
        )
        oppna(self.remiss, self.lakare)

    def test_skickade_visar_mina_remisser_men_inte_utkast(self):
        skicka_remiss(self.lakare, self.patient, self.hornhinna)  # någon annans
        spara_utkast(self.skoterska, self.patient)
        self.assertEqual(list(skickade(self.skoterska)), [self.remiss])

    def test_utkast(self):
        utk = spara_utkast(self.skoterska, self.patient)
        self.assertEqual(list(utkast(self.skoterska)), [utk])
        self.assertEqual(list(utkast(self.lakare)), [])

    def test_nytt_svar_markeras_tills_avsandaren_tittat(self):
        self.assertFalse(skickade(self.skoterska).get().nytt_svar)
        besvara(self.remiss, self.lakare, "Bedömning")
        self.assertTrue(skickade(self.skoterska).get().nytt_svar)
        oppna(self.remiss, self.skoterska)
        self.assertFalse(skickade(self.skoterska).get().nytt_svar)

    def test_att_komplettera_for_avsandare_och_grupp(self):
        kollega = User.objects.create_user(
            "199007071234", "x", yrkesroll="sjukskoterska", organisation=self.ogon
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
    def test_mina_omnamnanden(self):
        r = skicka_remiss(self.skoterska, self.patient, self.retina)
        omnamn(r, self.lakare, self.anna, "Din patient")
        self.assertEqual(mina_omnamnanden(self.anna).count(), 1)
        oppna(r, self.anna)
        self.assertEqual(mina_omnamnanden(self.anna, bara_olasta=True).count(), 0)
        self.assertEqual(mina_omnamnanden(self.anna).count(), 1)

    def test_patienten_ser_alla_skickade_remisser_om_sig(self):
        fran_personal = skicka_remiss(self.skoterska, self.patient, self.retina)
        egen = skicka_patientremiss(self.patientkonto, self.ogon, "Ont i ögat")
        spara_utkast(self.skoterska, self.patient)  # utkast syns inte
        self.assertEqual(
            set(patientens_remisser(self.patientkonto)), {fran_personal, egen}
        )
        self.assertEqual(list(patientens_remisser(self.lakare)), [])


class BradskaTest(RemissTestCase):
    def setUp(self):
        self.remiss = skicka_remiss(self.skoterska, self.patient, self.retina)
        satt_prioritet(self.remiss, self.lakare, P.PRIO_2)  # 30 dagar

    def test_ny_remiss_ar_i_tid(self):
        self.assertEqual(bradska(self.remiss), "i_tid")

    def test_snart(self):
        nu = self.remiss.skickad + datetime.timedelta(days=25)  # 5 av 30 dagar kvar
        self.assertEqual(bradska(self.remiss, nu), "snart")

    def test_forsenad(self):
        nu = self.remiss.skickad + datetime.timedelta(days=31)
        self.assertEqual(bradska(self.remiss, nu), "forsenad")

    def test_saknar_prio_har_egen_frist(self):
        ny = skicka_remiss(self.skoterska, self.patient, self.retina)
        nu = ny.skickad + datetime.timedelta(days=15)  # 14 dagar
        self.assertEqual(bradska(ny, nu), "forsenad")

    def test_avslutad_och_utkast_har_ingen_bradska(self):
        oppna(self.remiss, self.lakare)
        besvara(self.remiss, self.lakare, "Svar")
        self.assertIsNone(bradska(self.remiss, timezone.now() + datetime.timedelta(days=99)))
        self.assertIsNone(bradska(spara_utkast(self.skoterska, self.patient)))
