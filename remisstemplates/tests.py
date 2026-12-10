import io
import tempfile
from types import SimpleNamespace
from unittest import mock

from django import forms
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template import Context, Template
from django.test import TestCase, override_settings

from audit.models import Aktivitet
from files.models import Attachment
from files.services import attach, attachments_for
from files.tests import RemissFixture
from referrals.models import Remissmall
from referrals.services import skicka_remiss

from .pdf import _link_callback, export_pdf
from .services import build_form, save_answers

H = Aktivitet.Handelse

FALT = [
    {"namn": "orsak", "etikett": "Orsak", "typ": "text", "obligatorisk": True, "hjalptext": "hjälp"},
    {"namn": "anamnes", "etikett": "Anamnes", "typ": "lang_text"},
    {"namn": "oga", "etikett": "Öga", "typ": "val", "alternativ": ["Höger", "Vänster"]},
    {"namn": "akut", "etikett": "Akut", "typ": "kryssruta"},
    {"namn": "besok", "etikett": "Besöksdatum", "typ": "datum"},
    {"namn": "foto", "etikett": "Fundusfoto", "typ": "bild"},
]


def mall(**kw):
    """Osparad Remissmall - build_form behöver bara .falt."""
    return Remissmall(namn="Optiker", falt=kw.get("falt", FALT))


def tiny_png_upload(name="p.png"):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), "red").save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class BuildFormTests(TestCase):
    def test_field_types(self):
        f = build_form(mall())()
        expected = {"orsak": forms.CharField, "anamnes": forms.CharField, "oga": forms.ChoiceField,
                    "akut": forms.BooleanField, "besok": forms.DateField, "foto": forms.ImageField}
        for name, cls in expected.items():
            self.assertIsInstance(f.fields[name], cls)
        self.assertIsInstance(f.fields["anamnes"].widget, forms.Textarea)
        self.assertEqual((f.fields["orsak"].label, f.fields["orsak"].help_text), ("Orsak", "hjälp"))

    def test_required_enforced(self):
        F = build_form(mall())
        self.assertFalse(F(data={}).is_valid())
        self.assertTrue(F(data={"orsak": "Synnedsättning"}).is_valid())

    def test_choice_rejects_unknown_value(self):
        self.assertFalse(build_form(mall())(data={"orsak": "x", "oga": "Båda"}).is_valid())

    def test_empty_or_missing_mall_builds(self):
        self.assertTrue(build_form(mall(falt=[]))(data={}).is_valid())
        self.assertTrue(build_form(None)(data={}).is_valid())

    def test_junk_entries_in_falt_ignored(self):
        F = build_form(mall(falt=["skräp", {"etikett": "utan namn"}, {"namn": "ok", "typ": "text"}]))
        self.assertEqual(list(F().fields), ["ok"])

    def test_gif_rejected_by_form(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buf, format="GIF")
        form = build_form(mall())(data={"orsak": "x"},
                                  files={"foto": SimpleUploadedFile("a.gif", buf.getvalue(), "image/gif")})
        self.assertFalse(form.is_valid())
        self.assertIn("foto", form.errors)

    @override_settings(FILES_MAX_UPLOAD_SIZE=10)
    def test_too_large_image_rejected_by_form(self):
        form = build_form(mall())(data={"orsak": "x"}, files={"foto": tiny_png_upload()})
        self.assertFalse(form.is_valid())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class SaveAnswersTests(RemissFixture):
    def test_answers_saved_by_namn(self):
        form = build_form(mall())(
            data={"orsak": "Synnedsättning", "oga": "Höger", "akut": "on", "besok": "2026-12-02"},
            files={"foto": tiny_png_upload()},
        )
        self.assertTrue(form.is_valid(), form.errors)
        ans = save_answers(form, remiss=self.remiss, user=self.lakare)
        att = Attachment.objects.get(pk=ans["foto"])
        self.assertEqual((att.kind, att.filename, att.attached_by, att.remiss),
                         ("image", "p.png", self.lakare, self.remiss))
        self.assertEqual(ans["besok"], "2026-12-02")
        self.assertEqual(ans["orsak"], "Synnedsättning")
        self.assertIs(ans["akut"], True)

    def test_empty_optional_image_omitted(self):
        form = build_form(mall())(data={"orsak": "x"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn("foto", save_answers(form, remiss=self.remiss, user=self.lakare))
        self.assertFalse(Attachment.objects.exists())


class MallFixture(RemissFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.mall = Remissmall.objects.create(organisation=cls.ogon, namn="Optiker", falt=FALT)
        cls.remiss.mall = cls.mall
        cls.remiss.save(update_fields=["mall"])


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FilledTagTests(MallFixture):
    def render(self, svar, remiss=None):
        remiss = remiss or self.remiss
        remiss.mall_data = svar
        return Template("{% load remisstemplates_tags %}{% filled remiss %}").render(
            Context({"remiss": remiss}))

    def test_shows_labels_and_values(self):
        html = self.render({"orsak": "Synnedsättning", "akut": False})
        for text in ("Orsak", "Synnedsättning", "Nej"):
            self.assertIn(text, html)

    def test_missing_answer_shows_dash(self):
        self.assertIn("–", self.render({}))

    def test_remiss_without_mall_renders_nothing(self):
        self.remiss.mall = None
        self.assertNotIn("Orsak", self.render({"orsak": "x"}))

    def test_values_are_escaped(self):
        self.assertNotIn("<script>", self.render({"orsak": "<script>alert(1)</script>"}))

    def test_image_of_other_remiss_not_shown(self):
        other = skicka_remiss(self.lakare, self.patient, self.glaukom)
        foreign = attach(tiny_png_upload("hemlig.png"), remiss=other, kind="image")
        self.assertNotIn("hemlig.png", self.render({"foto": foreign.pk}))

    def test_image_of_own_remiss_shown(self):
        own = attach(tiny_png_upload("egen.png"), remiss=self.remiss, kind="image")
        self.assertIn("egen.png", self.render({"foto": own.pk}))

    def test_corrupt_or_non_int_image_answer_not_shown(self):
        own = attach(tiny_png_upload("egen.png"), remiss=self.remiss, kind="image")
        for bad in ("inte-ett-id", True, float(own.pk) + 0.9):
            self.assertNotIn("egen.png", self.render({"foto": bad}), bad)

    def test_non_image_attachment_not_shown_as_image(self):
        pdf = attach(ContentFile(b"%PDF-1.4", name="export.pdf"), remiss=self.remiss, kind="pdf")
        self.assertNotIn("export.pdf", self.render({"foto": pdf.pk}))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PdfTests(MallFixture):
    def setUp(self):
        img = attach(tiny_png_upload(), remiss=self.remiss, attached_by=self.lakare, kind="image")
        self.remiss.mall_data = {"orsak": "Synnedsättning åäö", "akut": True, "foto": img.pk}

    def test_export_pdf_attaches_and_logs(self):
        att = export_pdf(self.remiss, user=self.lakare)
        with att.stored_file.file.open("rb") as fh:
            data = fh.read()
        self.assertEqual(data[:4], b"%PDF")
        self.assertIn(b"/Subtype /Image", data)  # fundusfotot bäddades in
        self.assertEqual((att.kind, att.filename), ("pdf", f"remiss-{self.remiss.pk}.pdf"))
        self.assertTrue(Aktivitet.objects.filter(
            remiss=self.remiss, handelse=H.PDF_EXPORTERAD, anvandare=self.lakare).exists())

    def test_export_without_mall(self):
        self.remiss.mall = None
        self.assertEqual(export_pdf(self.remiss, user=self.lakare).kind, "pdf")

    def test_render_error_attaches_nothing(self):
        with mock.patch("remisstemplates.pdf.pisa.CreatePDF", return_value=SimpleNamespace(err=1)):
            with self.assertRaises(RuntimeError):
                export_pdf(self.remiss, user=self.lakare)
        self.assertFalse(attachments_for(self.remiss).filter(kind="pdf").exists())
        self.assertFalse(self.logged(H.PDF_EXPORTERAD))

    def test_link_callback_only_allows_data_uris(self):
        self.assertEqual(_link_callback("C:/Windows/win.ini", None), "")
        self.assertEqual(_link_callback("https://evil.example/x.png", None), "")
        self.assertEqual(_link_callback("data:image/png;base64,AA==", None), "data:image/png;base64,AA==")
