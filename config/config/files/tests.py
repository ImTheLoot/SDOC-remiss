import tempfile

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase, TransactionTestCase, override_settings

from accounts.permissions import require_view
from activitylog.services import history
from activitylog.verbs import ACCESS_DENIED, FILE_MISSING, FILE_UPLOADED

from .models import StoredFile
from .services import attach, attachments_for, download_response, remove, store

User = get_user_model()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class StoreTests(TestCase):
    def setUp(self):
        self.target = User.objects.create(username="target")
        self.user = User.objects.create(username="staff", is_staff=True)

    def test_dedup_keeps_each_filename(self):
        a = attach(ContentFile(b"same", name="a.pdf"), to=self.target, attached_by=self.user)
        b = attach(ContentFile(b"same", name="b.pdf"), to=self.target, attached_by=self.user)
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

    def test_odd_name_accepted_and_basename_kept(self):  # Review Focus 2
        a = attach(ContentFile(b"j", name="../../Journal.PDF"), to=self.target)
        self.assertEqual(a.filename, "Journal.PDF")

    def test_attach_logs_upload(self):
        attach(ContentFile(b"z", name="z.txt"), to=self.target, attached_by=self.user)
        self.assertTrue(history(self.target).filter(verb=FILE_UPLOADED).exists())

    def test_removed_not_listed(self):
        a = attach(ContentFile(b"r", name="r.txt"), to=self.target)
        remove(a, by=self.user)
        self.assertNotIn(a, attachments_for(self.target))

    def test_missing_file_404_and_logged(self):
        a = attach(ContentFile(b"m", name="m.txt"), to=self.target)
        sf = a.stored_file
        sf.file.storage.delete(sf.file.name)  # raden finns kvar, filen saknas på disk
        with self.assertRaises(Http404):
            download_response(a)
        self.assertTrue(history(self.target).filter(verb=FILE_MISSING).exists())


class PermissionTests(TestCase):
    def setUp(self):
        self.target = User.objects.create(username="target")
        self.non_staff = User.objects.create(username="patient")

    def test_require_view_denies_and_logs(self):
        with self.assertRaises(PermissionDenied):
            require_view(self.non_staff, self.target)
        self.assertTrue(history(self.target).filter(verb=ACCESS_DENIED).exists())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(), FILES_UPLOAD_TARGETS=["accounts.user"])
class FileViewTests(TestCase):
    def setUp(self):
        from django.contrib.contenttypes.models import ContentType
        from django.urls import reverse

        self.reverse = reverse
        self.target = User.objects.create(username="target")
        self.staff = User.objects.create(username="staff", is_staff=True)
        self.non_staff = User.objects.create(username="patient")
        self.att = attach(ContentFile(b"journal", name="j.txt"), to=self.target)
        self.png_att = attach(ContentFile(b"png", name="p.png"), to=self.target)
        ct = ContentType.objects.get_for_model(self.target)
        self.upload_url = reverse("files:upload", args=[ct.pk, self.target.pk])

    def get(self, att, qs=""):
        return self.client.get(self.reverse("files:download", args=[att.pk]) + qs)

    def test_download_non_staff_403_logged(self):
        self.client.force_login(self.non_staff)
        self.assertEqual(self.get(self.att).status_code, 403)
        self.assertTrue(history(self.target).filter(verb=ACCESS_DENIED).exists())

    def test_download_staff_ok_logged(self):
        from activitylog.verbs import FILE_DOWNLOADED

        self.client.force_login(self.staff)
        r = self.get(self.att)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"journal")
        self.assertTrue(history(self.target).filter(verb=FILE_DOWNLOADED).exists())

    def test_inline_only_for_image_pdf(self):
        self.client.force_login(self.staff)
        self.assertTrue(self.get(self.png_att, "?inline=1")["Content-Disposition"].startswith("inline"))
        self.assertTrue(self.get(self.att, "?inline=1")["Content-Disposition"].startswith("attachment"))

    def test_removed_attachment_404(self):  # Review Focus 3
        remove(self.att, by=self.staff)
        self.client.force_login(self.staff)
        self.assertEqual(self.get(self.att).status_code, 404)

    def test_upload_ok_redirects_to_next(self):
        self.client.force_login(self.staff)
        r = self.client.post(self.upload_url + "?next=/remiss/1/", {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r["Location"], "/remiss/1/")
        self.assertTrue(attachments_for(self.target).filter(filename="a.txt").exists())

    def test_upload_offsite_next_redirects_home(self):  # Review Focus 1
        self.client.force_login(self.staff)
        r = self.client.post(self.upload_url + "?next=https://evil.example", {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r["Location"], "/")

    def test_upload_non_staff_403(self):
        self.client.force_login(self.non_staff)
        r = self.client.post(self.upload_url, {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r.status_code, 403)

    def test_upload_without_file_is_400(self):  # Review Focus 4
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.upload_url, {}).status_code, 400)

    def test_upload_bad_extension_is_400_nothing_saved(self):
        import hashlib

        self.client.force_login(self.staff)
        r = self.client.post(self.upload_url, {"file": SimpleUploadedFile("x.exe", b"x")})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(StoredFile.objects.filter(sha256=hashlib.sha256(b"x").hexdigest()).exists())

    def test_remove_view(self):
        self.client.force_login(self.staff)
        r = self.client.post(self.reverse("files:remove", args=[self.att.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertNotIn(self.att, attachments_for(self.target))

    def test_partial_lists_attachments(self):
        from django.template import Context, Template

        html = Template('{% include "files/_attachments.html" with obj=obj %}').render(
            Context({"obj": self.target, "request": None}))
        self.assertIn("j.txt", html)
        self.assertIn(self.upload_url, html)

    # --- deferred minors -----------------------------------------------------------
    def test_upload_to_model_not_in_allowlist_404(self):
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(ContentType)
        self.client.force_login(self.staff)
        r = self.client.post(self.reverse("files:upload", args=[ct.pk, ct.pk]),
                             {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r.status_code, 404)

    def test_upload_to_stale_content_type_404(self):
        from django.contrib.contenttypes.models import ContentType

        ghost = ContentType.objects.create(app_label="gone", model="ghost")
        self.client.force_login(self.staff)
        r = self.client.post(self.reverse("files:upload", args=[ghost.pk, 1]),
                             {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r.status_code, 404)

    def test_upload_kind_must_be_allowed(self):
        self.client.force_login(self.staff)
        bad = self.client.post(self.upload_url, {"file": SimpleUploadedFile("a.txt", b"a"), "kind": "pdf"})
        ok = self.client.post(self.upload_url, {"file": SimpleUploadedFile("b.txt", b"b"), "kind": "journal"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(attachments_for(self.target).filter(filename="b.txt", kind="journal").exists())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class StoreRobustnessTests(TestCase):
    def test_partial_hides_upload_for_non_target_models(self):
        from django.template import Context, Template

        html = Template('{% include "files/_attachments.html" with obj=obj %}').render(
            Context({"obj": self.target, "request": None}))
        self.assertNotIn('type="file"', html)  # FILES_UPLOAD_TARGETS är tom som standard

    def setUp(self):
        self.target = User.objects.create(username="target")

    def test_long_filename_truncated_keeping_extension(self):
        a = attach(ContentFile(b"long", name="x" * 300 + ".txt"), to=self.target)
        a.refresh_from_db()
        self.assertLessEqual(len(a.filename), 255)
        self.assertTrue(a.filename.endswith(".txt"))
        with a.stored_file.file.open("rb") as fh:
            self.assertEqual(fh.read(), b"long")

    def test_dedup_race_leaves_no_orphan_file(self):
        import os
        from unittest import mock

        from django.conf import settings

        first = store(ContentFile(b"race", name="r1.txt"))
        real_filter = StoredFile.objects.filter

        def miss_first_lookup(*args, **kwargs):  # den andra uppladdningen "ser inte" den första
            qs = real_filter(*args, **kwargs)
            return qs.none() if "sha256" in kwargs else qs

        with mock.patch.object(StoredFile.objects, "filter", side_effect=miss_first_lookup):
            second = store(ContentFile(b"race", name="r2.txt"))
        self.assertEqual(second.pk, first.pk)
        folder = os.path.dirname(os.path.join(settings.MEDIA_ROOT, first.file.name))
        self.assertEqual([f for f in os.listdir(folder) if f.startswith("r2")], [])  # förlorarens kopia borta

    def test_dedup_heals_file_missing_on_disk(self):
        first = store(ContentFile(b"heal", name="h.txt"))
        first.file.storage.delete(first.file.name)
        again = store(ContentFile(b"heal", name="h.txt"))
        self.assertEqual(again.pk, first.pk)
        with again.file.open("rb") as fh:
            self.assertEqual(fh.read(), b"heal")


class AttachmentFilenameMigrationTests(TransactionTestCase):
    """0002 ska flytta original_name till Attachment.filename innan kolumnen tas bort."""

    def test_backfill(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        executor.migrate([("files", "0001_initial")])
        old = executor.loader.project_state([("files", "0001_initial")]).apps
        OldStored = old.get_model("files", "StoredFile")
        OldAttachment = old.get_model("files", "Attachment")
        ct = old.get_model("contenttypes", "ContentType").objects.get(app_label="accounts", model="user")
        sf = OldStored.objects.create(file="files/x.pdf", original_name="Journal.pdf", sha256="a" * 64)
        att = OldAttachment.objects.create(stored_file=sf, content_type_id=ct.pk, object_id=1)

        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        from files.models import Attachment
        self.assertEqual(Attachment.objects.get(pk=att.pk).filename, "Journal.pdf")
