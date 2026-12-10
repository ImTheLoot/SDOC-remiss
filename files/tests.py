import hashlib
import os
import tempfile
from unittest import mock

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.template import Context, Template
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Grupp, Organisation, User
from audit.models import Aktivitet
from referrals.models import Patient
from referrals.services import skicka_remiss

from .models import StoredFile
from .services import attach, attachments_for, download_response, remove, store

H = Aktivitet.Handelse


class RemissFixture(TestCase):
    """En remiss från lakare till gruppen retina (mottagare är medlem). utomstaende får inte se den."""

    @classmethod
    def setUpTestData(cls):
        cls.ogon = Organisation.objects.create(namn="Ögonkliniken")
        cls.lakare = User.objects.create_user("199001011234", "x", yrkesroll="lakare", organisation=cls.ogon)
        cls.mottagare = User.objects.create_user("199002021234", "x", yrkesroll="lakare", organisation=cls.ogon)
        cls.utomstaende = User.objects.create_user("199003031234", "x", yrkesroll="lakare", organisation=cls.ogon)
        cls.retina = Grupp.objects.create(namn="Retina", organisation=cls.ogon)
        cls.retina.medlemmar.add(cls.mottagare)
        cls.glaukom = Grupp.objects.create(namn="Glaukom", organisation=cls.ogon)
        cls.glaukom.medlemmar.add(cls.utomstaende)
        cls.patient = Patient.objects.create(personnummer="198001011111", fornamn="Pelle", efternamn="Patient")
        cls.remiss = skicka_remiss(cls.lakare, cls.patient, cls.retina, anledning="Synnedsättning")

    def logged(self, handelse):
        return Aktivitet.objects.filter(remiss=self.remiss, handelse=handelse).exists()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class StoreTests(RemissFixture):
    def test_dedup_keeps_each_filename(self):
        a = attach(ContentFile(b"same", name="a.pdf"), remiss=self.remiss, attached_by=self.lakare)
        b = attach(ContentFile(b"same", name="b.pdf"), remiss=self.remiss, attached_by=self.lakare)
        self.assertEqual(StoredFile.objects.count(), 1)
        self.assertEqual((a.filename, b.filename), ("a.pdf", "b.pdf"))

    def test_mime_from_extension_not_client(self):
        f = SimpleUploadedFile("x.png", b"data", content_type="text/html")
        self.assertEqual(store(f).mime_type, "image/png")

    def test_rejects_bad_extension(self):
        with self.assertRaises(ValidationError):
            store(ContentFile(b"x", name="evil.exe"))

    @override_settings(FILES_MAX_UPLOAD_SIZE=3)
    def test_rejects_too_large(self):
        with self.assertRaises(ValidationError):
            store(ContentFile(b"1234", name="a.txt"))

    def test_odd_name_accepted_and_basename_kept(self):
        a = attach(ContentFile(b"j", name="../../Journal.PDF"), remiss=self.remiss)
        self.assertEqual(a.filename, "Journal.PDF")

    def test_attach_logs_upload(self):
        attach(ContentFile(b"z", name="z.txt"), remiss=self.remiss, attached_by=self.lakare)
        self.assertTrue(self.logged(H.FIL_UPPLADDAD))

    def test_removed_not_listed_and_logged(self):
        a = attach(ContentFile(b"r", name="r.txt"), remiss=self.remiss)
        remove(a, by=self.lakare)
        self.assertNotIn(a, attachments_for(self.remiss))
        self.assertTrue(self.logged(H.FIL_BORTTAGEN))

    def test_missing_file_404_and_logged(self):
        a = attach(ContentFile(b"m", name="m.txt"), remiss=self.remiss)
        sf = a.stored_file
        sf.file.storage.delete(sf.file.name)  # raden finns kvar, filen saknas på disk
        with self.assertRaises(Http404):
            download_response(a)
        self.assertTrue(self.logged(H.FIL_SAKNAS))

    def test_long_filename_truncated_keeping_extension(self):
        a = attach(ContentFile(b"long", name="x" * 300 + ".txt"), remiss=self.remiss)
        a.refresh_from_db()
        self.assertLessEqual(len(a.filename), 255)
        self.assertTrue(a.filename.endswith(".txt"))

    def test_dedup_race_leaves_no_orphan_file(self):
        first = store(ContentFile(b"race", name="r1.txt"))
        real_filter = StoredFile.objects.filter

        def miss_first_lookup(*args, **kwargs):  # den andra uppladdningen "ser inte" den första
            qs = real_filter(*args, **kwargs)
            return qs.none() if "sha256" in kwargs else qs

        with mock.patch.object(StoredFile.objects, "filter", side_effect=miss_first_lookup):
            second = store(ContentFile(b"race", name="r2.txt"))
        self.assertEqual(second.pk, first.pk)
        folder = os.path.dirname(os.path.join(settings.MEDIA_ROOT, first.file.name))
        self.assertEqual([f for f in os.listdir(folder) if f.startswith("r2")], [])

    def test_dedup_heals_file_missing_on_disk(self):
        first = store(ContentFile(b"heal", name="h.txt"))
        first.file.storage.delete(first.file.name)
        again = store(ContentFile(b"heal", name="h.txt"))
        self.assertEqual(again.pk, first.pk)
        with again.file.open("rb") as fh:
            self.assertEqual(fh.read(), b"heal")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FileViewTests(RemissFixture):
    def setUp(self):
        self.att = attach(ContentFile(b"journal", name="j.txt"), remiss=self.remiss)
        self.png_att = attach(ContentFile(b"png", name="p.png"), remiss=self.remiss)
        self.upload_url = reverse("files:upload", args=[self.remiss.pk])

    def get(self, att, qs=""):
        return self.client.get(reverse("files:download", args=[att.pk]) + qs)

    def test_download_outsider_403_logged(self):
        self.client.force_login(self.utomstaende)
        self.assertEqual(self.get(self.att).status_code, 403)
        self.assertTrue(self.logged(H.ATKOMST_NEKAD))

    def test_download_recipient_ok_logged(self):
        self.client.force_login(self.mottagare)
        r = self.get(self.att)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"journal")
        self.assertTrue(self.logged(H.FIL_NEDLADDAD))

    def test_inline_only_for_image_pdf(self):
        self.client.force_login(self.mottagare)
        self.assertTrue(self.get(self.png_att, "?inline=1")["Content-Disposition"].startswith("inline"))
        self.assertTrue(self.get(self.att, "?inline=1")["Content-Disposition"].startswith("attachment"))

    def test_removed_attachment_404(self):
        remove(self.att, by=self.lakare)
        self.client.force_login(self.mottagare)
        self.assertEqual(self.get(self.att).status_code, 404)

    def test_upload_ok_redirects_to_next(self):
        self.client.force_login(self.lakare)
        r = self.client.post(self.upload_url + "?next=/remiss/1/", {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r["Location"], "/remiss/1/")
        self.assertTrue(attachments_for(self.remiss).filter(filename="a.txt").exists())

    def test_upload_offsite_next_redirects_home(self):
        self.client.force_login(self.lakare)
        r = self.client.post(self.upload_url + "?next=https://evil.example", {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r["Location"], "/")

    def test_upload_outsider_403(self):
        self.client.force_login(self.utomstaende)
        r = self.client.post(self.upload_url, {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r.status_code, 403)

    def test_upload_unknown_remiss_404(self):
        self.client.force_login(self.lakare)
        r = self.client.post(reverse("files:upload", args=[999999]), {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r.status_code, 404)

    def test_upload_without_file_is_400(self):
        self.client.force_login(self.lakare)
        self.assertEqual(self.client.post(self.upload_url, {}).status_code, 400)

    def test_upload_bad_extension_is_400_nothing_saved(self):
        self.client.force_login(self.lakare)
        r = self.client.post(self.upload_url, {"file": SimpleUploadedFile("x.exe", b"x")})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(StoredFile.objects.filter(sha256=hashlib.sha256(b"x").hexdigest()).exists())

    def test_upload_kind_must_be_allowed(self):
        self.client.force_login(self.lakare)
        bad = self.client.post(self.upload_url, {"file": SimpleUploadedFile("a.txt", b"a"), "kind": "pdf"})
        ok = self.client.post(self.upload_url, {"file": SimpleUploadedFile("b.txt", b"b"), "kind": "journal"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(attachments_for(self.remiss).filter(filename="b.txt", kind="journal").exists())

    def test_remove_view(self):
        self.client.force_login(self.mottagare)
        r = self.client.post(reverse("files:remove", args=[self.att.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertNotIn(self.att, attachments_for(self.remiss))

    def test_partial_lists_attachments(self):
        html = Template('{% include "files/_attachments.html" %}').render(
            Context({"remiss": self.remiss, "request": None}))
        self.assertIn("j.txt", html)
        self.assertIn(self.upload_url, html)
