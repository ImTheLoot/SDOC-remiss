import datetime

from django.test import TestCase

from accounts.models import Inkorg, User, Verksamhet
from referrals.models import Patient, Remiss, Tagg

from .logg import logga
from .models import Aktivitet
from .queries import (
    ej_levererade,
    far_se_logg,
    filtrera_logg,
    obevakade_inkorgar,
    remissens_tidslinje,
    synlig_logg,
)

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
        from django.contrib import admin as django_admin
        from django.test import RequestFactory

        # Kör mixinen direkt, som admin gör när en remiss sparas
        request = RequestFactory().post("/")
        request.user = self.admin
        django_admin.site._registry[Remiss].log_change(request, remiss, "")
        rad = self.admin_rader().get()
        self.assertEqual(rad.verksamhet, self.ogon)
        self.assertEqual(rad.remiss, remiss)

    def test_remiss_kan_inte_raderas_i_admin(self):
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
        self.assertEqual(svar.status_code, 403)  # 403 = förbjudet
        self.assertTrue(Remiss.objects.filter(pk=remiss.pk).exists())
        self.assertFalse(self.admin_rader().exists())

    def test_anvandare_kan_inte_raderas_i_admin(self):
        svar = self.client.post(
            f"/admin/accounts/user/{self.lakare.pk}/delete/", {"post": "yes"}
        )
        self.assertEqual(svar.status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.lakare.pk).exists())

    def test_alla_projektets_adminsidor_loggar(self):
        """Fångar nya admin-sidor som glömmer mixinen."""
        from django.contrib import admin as django_admin

        from .mixins import LoggaAdminMixin

        for modell, modeladmin in django_admin.site._registry.items():
            app = modell._meta.app_label
            if app in {"accounts", "referrals", "documents"}:
                with self.subTest(modell=modell._meta.label):
                    self.assertIsInstance(modeladmin, LoggaAdminMixin)


class SynligLoggTest(TestCase):
    """Verksamhetsadmin ser bara sin egen verksamhets logg."""

    @classmethod
    def setUpTestData(cls):
        cls.ogon = Verksamhet.objects.create(namn="Ögonkliniken")
        cls.vc = Verksamhet.objects.create(namn="Vårdcentralen")

        cls.superuser = User.objects.create_superuser("190001010000", "x")
        cls.ogon_admin = User.objects.create_user(
            "197001011234", "x", yrkesroll="lakare", verksamhet=cls.ogon,
            ar_verksamhetsadmin=True, is_staff=True,
        )
        cls.vc_admin = User.objects.create_user(
            "197002021234", "x", yrkesroll="distriktslakare", verksamhet=cls.vc,
            ar_verksamhetsadmin=True, is_staff=True,
        )
        cls.ogonlakare = User.objects.create_user(
            "199001011234", "x", yrkesroll="lakare", verksamhet=cls.ogon, is_staff=True,
        )
        cls.distriktslakare = User.objects.create_user(
            "199002021234", "x", yrkesroll="distriktslakare", verksamhet=cls.vc,
        )

        # En rad i varje verksamhet som inte har med remisser att göra
        cls.ogon_rad = logga(H.INLOGGNING, cls.ogonlakare)
        cls.vc_rad = logga(H.INLOGGNING, cls.distriktslakare)

        # Vårdcentralen skickar en remiss till ögonkliniken.
        # Raden loggas hos ögonkliniken (mottagaren).
        patient = Patient.objects.create(
            personnummer="198001011111", fornamn="P", efternamn="Q",
            fodelsedatum=datetime.date(1980, 1, 1),
        )
        retina = Inkorg.objects.create(namn="Retina", verksamhet=cls.ogon)
        remiss = Remiss.objects.create(
            patient=patient, avsandare=cls.distriktslakare, mottagare_inkorg=retina
        )
        cls.oppnad_rad = logga(H.OPPNAD, cls.ogonlakare, remiss)

    def synliga(self, anvandare):
        return set(synlig_logg(anvandare))

    def test_superuser_ser_allt(self):
        self.assertEqual(
            self.synliga(self.superuser), {self.ogon_rad, self.vc_rad, self.oppnad_rad}
        )

    def test_verksamhetsadmin_ser_egen_verksamhet(self):
        self.assertEqual(self.synliga(self.ogon_admin), {self.ogon_rad, self.oppnad_rad})

    def test_avsandarens_admin_ser_att_remissen_oppnats(self):
        # "Har den kommit fram? Har någon öppnat den?" från avsändarens sida
        self.assertEqual(self.synliga(self.vc_admin), {self.vc_rad, self.oppnad_rad})

    def test_inaktiv_admin_ser_inget(self):
        self.ogon_admin.is_active = False
        self.ogon_admin.save()
        self.assertEqual(self.synliga(self.ogon_admin), set())

    def test_vanlig_personal_ser_inget(self):
        self.assertEqual(self.synliga(self.ogonlakare), set())
        self.assertFalse(far_se_logg(self.ogonlakare))

    def test_admin_utan_verksamhet_ser_inget(self):
        self.ogon_admin.verksamhet = None
        self.ogon_admin.save()
        self.assertEqual(self.synliga(self.ogon_admin), set())

    # --- i Django admin ---

    def test_verksamhetsadmin_ser_listan_med_bara_egna_rader(self):
        self.client.force_login(self.ogon_admin)
        svar = self.client.get("/admin/audit/aktivitet/")
        self.assertEqual(svar.status_code, 200)
        rader = set(svar.context["cl"].result_list)
        self.assertIn(self.ogon_rad, rader)
        self.assertIn(self.oppnad_rad, rader)
        self.assertNotIn(self.vc_rad, rader)
        # Övriga rader är adminens egen inloggning (force_login loggas också)
        for rad in rader - {self.ogon_rad, self.oppnad_rad}:
            self.assertEqual(rad.handelse, H.INLOGGNING)
            self.assertEqual(rad.anvandare, self.ogon_admin)

    def test_verksamhetsadmin_kan_inte_oppna_annan_verksamhets_rad(self):
        self.client.force_login(self.ogon_admin)
        svar = self.client.get(f"/admin/audit/aktivitet/{self.vc_rad.pk}/change/")
        self.assertNotEqual(svar.status_code, 200)  # Django skickar tillbaka till start

    def test_verksamhetsadmin_ser_audit_pa_startsidan(self):
        self.client.force_login(self.ogon_admin)
        svar = self.client.get("/admin/")
        self.assertContains(svar, "/admin/audit/aktivitet/")

    def test_vanlig_personal_nekas(self):
        self.client.force_login(self.ogonlakare)  # is_staff men inte admin
        svar = self.client.get("/admin/audit/aktivitet/")
        self.assertEqual(svar.status_code, 403)

    def test_verksamhetsfiltret_visas_bara_for_superuser(self):
        self.client.force_login(self.ogon_admin)
        svar = self.client.get("/admin/audit/aktivitet/")
        self.assertNotContains(svar, "Vårdcentralen")


class AdminFragorTest(TestCase):
    """Frågorna admin ställer till loggen: tidslinje, fastnade remisser, obevakade inkorgar."""

    @classmethod
    def setUpTestData(cls):
        cls.ogon = Verksamhet.objects.create(namn="Ögonkliniken")
        cls.vc = Verksamhet.objects.create(namn="Vårdcentralen")
        cls.tredje = Verksamhet.objects.create(namn="Hudkliniken")

        def admin_for(pnr, verksamhet):
            return User.objects.create_user(
                pnr, "x", yrkesroll="lakare", verksamhet=verksamhet, ar_verksamhetsadmin=True
            )

        cls.ogon_admin = admin_for("197001011234", cls.ogon)
        cls.vc_admin = admin_for("197002021234", cls.vc)
        cls.hud_admin = admin_for("197003031234", cls.tredje)
        cls.superuser = User.objects.create_superuser("190001010000", "x")

        cls.lakare = User.objects.create_user(
            "199001011234", "x", yrkesroll="lakare", verksamhet=cls.ogon
        )
        cls.distriktslakare = User.objects.create_user(
            "199002021234", "x", yrkesroll="distriktslakare", verksamhet=cls.vc
        )
        cls.patient = Patient.objects.create(
            personnummer="198001011111", fornamn="P", efternamn="Q",
            fodelsedatum=datetime.date(1980, 1, 1),
        )
        cls.retina = Inkorg.objects.create(namn="Retina", verksamhet=cls.ogon)
        cls.retina.medlemmar.add(cls.lakare)
        cls.glaukom = Inkorg.objects.create(namn="Glaukom", verksamhet=cls.ogon)  # ingen medlem

    def skicka(self, mottagare):
        from referrals.services import skicka_remiss

        return skicka_remiss(self.distriktslakare, self.patient, mottagare)

    # --- remissens_tidslinje ---

    def test_tidslinjen_ar_i_ordning(self):
        from referrals.services import oppna

        remiss = self.skicka(self.retina)
        oppna(remiss, self.lakare)
        handelser = [r.handelse for r in remissens_tidslinje(remiss, self.ogon_admin)]
        self.assertEqual(handelser, [H.REMISS_SKAPAD, H.LEVERERAD, H.OPPNAD])

    def test_tidslinjen_visar_vem_som_oppnade_och_nar(self):
        from referrals.services import oppna

        remiss = self.skicka(self.retina)
        oppna(remiss, self.lakare)
        oppnad = remissens_tidslinje(remiss, self.vc_admin).get(handelse=H.OPPNAD)
        self.assertEqual(oppnad.anvandare, self.lakare)
        self.assertIsNotNone(oppnad.tidpunkt)

    def test_avsandarens_admin_ser_hela_tidslinjen(self):
        remiss = self.skicka(self.retina)
        self.assertEqual(remissens_tidslinje(remiss, self.vc_admin).count(), 2)

    def test_annan_verksamhet_ser_ingen_tidslinje(self):
        remiss = self.skicka(self.retina)
        self.assertEqual(remissens_tidslinje(remiss, self.hud_admin).count(), 0)
        self.assertEqual(remissens_tidslinje(remiss, self.lakare).count(), 0)

    # --- filtrera_logg ---

    def test_filtrera_pa_handelse_och_anvandare(self):
        logga(H.INLOGGNING, self.lakare)
        logga(H.INLOGGNING, self.ogon_admin)
        logga(H.INLOGGNING_MISSLYCKAD, self.lakare)
        logg = synlig_logg(self.ogon_admin)
        self.assertEqual(filtrera_logg(logg, handelse=H.INLOGGNING).count(), 2)
        self.assertEqual(filtrera_logg(logg, anvandare=self.lakare).count(), 2)
        self.assertEqual(
            filtrera_logg(logg, anvandare=self.lakare, handelse=H.INLOGGNING).count(), 1
        )
        self.assertEqual(filtrera_logg(logg).count(), 3)  # inga filter = allt

    def test_filtrera_pa_datum(self):
        gammal = logga(H.INLOGGNING, self.lakare)
        Aktivitet.objects.filter(pk=gammal.pk).update(
            tidpunkt=gammal.tidpunkt - datetime.timedelta(days=10)
        )
        ny = logga(H.INLOGGNING, self.lakare)
        logg = synlig_logg(self.ogon_admin)
        idag = ny.tidpunkt.date()
        self.assertEqual(list(filtrera_logg(logg, fran=idag)), [ny])
        self.assertEqual(
            list(filtrera_logg(logg, till=idag - datetime.timedelta(days=1))),
            [Aktivitet.objects.get(pk=gammal.pk)],
        )

    # --- ej_levererade ---

    def test_fastnad_remiss_syns_hos_mottagande_och_avsandande_admin(self):
        fast = self.skicka(self.glaukom)
        self.skicka(self.retina)  # levererad, ska inte synas
        self.assertEqual(list(ej_levererade(self.ogon_admin)), [fast])
        self.assertEqual(list(ej_levererade(self.vc_admin)), [fast])
        self.assertEqual(list(ej_levererade(self.superuser)), [fast])

    def test_fastnad_remiss_syns_inte_for_andra(self):
        self.skicka(self.glaukom)
        self.assertEqual(list(ej_levererade(self.hud_admin)), [])
        self.assertEqual(list(ej_levererade(self.lakare)), [])

    # --- obevakade_inkorgar ---

    def test_inkorg_utan_medlemmar_ar_obevakad(self):
        self.assertEqual(list(obevakade_inkorgar(self.ogon_admin)), [self.glaukom])

    def test_inkorg_med_bara_inaktiva_medlemmar_ar_obevakad(self):
        self.lakare.is_active = False
        self.lakare.save()
        self.assertEqual(
            set(obevakade_inkorgar(self.ogon_admin)), {self.glaukom, self.retina}
        )

    def test_omdirigering_gor_inkorgen_bevakad(self):
        self.glaukom.omdirigera_till = self.lakare
        self.glaukom.save()
        self.assertEqual(list(obevakade_inkorgar(self.ogon_admin)), [])

    def test_omdirigering_till_inaktiv_person_racker_inte(self):
        self.glaukom.omdirigera_till = self.distriktslakare
        self.glaukom.save()
        self.distriktslakare.is_active = False
        self.distriktslakare.save()
        self.assertEqual(list(obevakade_inkorgar(self.ogon_admin)), [self.glaukom])

    def test_bara_egen_verksamhets_inkorgar(self):
        self.assertEqual(list(obevakade_inkorgar(self.vc_admin)), [])
        self.assertEqual(list(obevakade_inkorgar(self.lakare)), [])
        self.assertIn(self.glaukom, obevakade_inkorgar(self.superuser))


class IndexTest(TestCase):
    """Indexen finns i databasen (dvs. migrationen är körd)."""

    def test_index_finns(self):
        from django.db import connection

        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, Aktivitet._meta.db_table
            )
        for namn in [
            "akt_verksamhet_tid_idx",
            "akt_remiss_tid_idx",
            "akt_anvandare_tid_idx",
            "akt_tid_idx",
        ]:
            with self.subTest(index=namn):
                self.assertIn(namn, constraints)
                self.assertTrue(constraints[namn]["index"])
