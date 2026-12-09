import io
import json
import tempfile
from types import SimpleNamespace
from unittest import mock

from django import forms
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template import Context
from django.template import Template as DjangoTemplate
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Verksamhet
from audit.models import Aktivitet
from files.models import Attachment
from files.services import attach, attachments_for
from files.tests import RemissFixture
from referrals.services import skicka_remiss

from .models import Field, Section, Template
from .pdf import _link_callback, export_pdf
from .services import build_form, save_answers, snapshot

H = Aktivitet.Handelse


class SnapshotTests(TestCase):
    def setUp(self):
        self.t = Template.objects.create(name="Optiker")
        s = Section.objects.create(template=self.t, order=1, heading="Syn")
        Field.objects.create(section=s, order=2, kind="text", label="B")
        Field.objects.create(section=s, order=1, kind="image", label="A", required=True)

    def test_snapshot_shape_and_order(self):
        snap = snapshot(self.t)
        self.assertEqual(snap["name"], "Optiker")
        self.assertEqual(snap["template_id"], self.t.pk)
        fields = snap["sections"][0]["fields"]
        self.assertEqual([f["label"] for f in fields], ["A", "B"])
        self.assertEqual(fields[0]["kind"], "image")
        self.assertTrue(fields[0]["required"])
        self.assertEqual(set(fields[0]), {"id", "kind", "label", "help_text", "required", "choices"})

    def test_snapshot_unchanged_after_edit(self):
        snap = snapshot(self.t)
        Field.objects.update(label="changed")
        self.assertNotIn("changed", json.dumps(snap))


class BuilderViewTests(TestCase):
    def setUp(self):
        self.ogon = Verksamhet.objects.create(namn="Ögonkliniken")
        self.admin = User.objects.create_user("197001011234", "x", verksamhet=self.ogon,
                                              ar_verksamhetsadmin=True)
        self.lakare = User.objects.create_user("199001011234", "x", yrkesroll="lakare", verksamhet=self.ogon)
        self.t = Template.objects.create(name="Optiker", verksamhet=self.ogon)
        self.s = Section.objects.create(template=self.t, order=1, heading="Syn")

    def test_builder_403_for_non_admin(self):
        self.client.force_login(self.lakare)
        for url in (
            reverse("remisstemplates:list"),
            reverse("remisstemplates:new"),
            reverse("remisstemplates:edit", args=[self.t.pk]),
            reverse("remisstemplates:section", args=[self.t.pk, self.s.pk]),
        ):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_admin_of_other_verksamhet_gets_404(self):
        annan = Verksamhet.objects.create(namn="Hudkliniken")
        other_admin = User.objects.create_user("197002021234", "x", verksamhet=annan, ar_verksamhetsadmin=True)
        self.client.force_login(other_admin)
        self.assertEqual(self.client.get(reverse("remisstemplates:edit", args=[self.t.pk])).status_code, 404)
        self.assertEqual(self.client.get(
            reverse("remisstemplates:section", args=[self.t.pk, self.s.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("remisstemplates:list")), "Optiker")

    def test_create_template_gets_admins_verksamhet(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("remisstemplates:new"), {"name": "Ny", "is_active": "on"})
        t = Template.objects.get(name="Ny")
        self.assertRedirects(r, reverse("remisstemplates:edit", args=[t.pk]))
        self.assertEqual(t.verksamhet, self.ogon)

    def test_add_section_via_template_formset(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("remisstemplates:edit", args=[self.t.pk]), {
            "name": "Optiker", "is_active": "on",
            "sections-TOTAL_FORMS": "2", "sections-INITIAL_FORMS": "1",
            "sections-MIN_NUM_FORMS": "0", "sections-MAX_NUM_FORMS": "1000",
            "sections-0-id": str(self.s.pk), "sections-0-order": "1", "sections-0-heading": "Syn",
            "sections-1-order": "2", "sections-1-heading": "Anamnes",
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(list(self.t.sections.values_list("heading", flat=True)), ["Syn", "Anamnes"])

    def test_add_choice_field_via_section_formset(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("remisstemplates:section", args=[self.t.pk, self.s.pk]), {
            "fields-TOTAL_FORMS": "1", "fields-INITIAL_FORMS": "0",
            "fields-MIN_NUM_FORMS": "0", "fields-MAX_NUM_FORMS": "1000",
            "fields-0-order": "1", "fields-0-kind": "choice", "fields-0-label": "Öga",
            "fields-0-help_text": "", "fields-0-required": "on", "fields-0-choices": "Höger\r\nVänster\r\n\r\n",
        })
        self.assertEqual(r.status_code, 302)
        f = Field.objects.get()
        self.assertEqual((f.kind, f.label, f.required, f.choices), ("choice", "Öga", True, ["Höger", "Vänster"]))

    def test_section_of_other_template_404(self):
        other = Template.objects.create(name="Annan", verksamhet=self.ogon)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("remisstemplates:section", args=[other.pk, self.s.pk]))
        self.assertEqual(r.status_code, 404)


# --- dynamiskt formulär, svar, visning -------------------------------------------------
TEXT, AREA, CHOICE, CHECK, DATE, IMAGE = 1, 2, 3, 4, 5, 6


def _f(id, kind, label, required=False, choices=()):
    return {"id": id, "kind": kind, "label": label, "help_text": f"hjälp {id}",
            "required": required, "choices": list(choices)}


SNAP = {"template_id": 1, "name": "Optiker", "sections": [
    {"heading": "Patient", "fields": [
        _f(TEXT, "text", "Orsak", required=True),
        _f(AREA, "textarea", "Anamnes"),
        _f(CHOICE, "choice", "Öga", choices=["Höger", "Vänster"]),
        _f(CHECK, "checkbox", "Akut"),
        _f(DATE, "date", "Besöksdatum"),
        _f(IMAGE, "image", "Fundusfoto"),
    ]},
]}


def tiny_png_upload(name="p.png"):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), "red").save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


def render_filled(remiss):
    return DjangoTemplate("{% load remisstemplates_tags %}{% filled remiss %}").render(
        Context({"remiss": remiss}))


class BuildFormTests(TestCase):
    def test_field_types(self):
        f = build_form(SNAP)()
        expected = {TEXT: forms.CharField, AREA: forms.CharField, CHOICE: forms.ChoiceField,
                    CHECK: forms.BooleanField, DATE: forms.DateField, IMAGE: forms.ImageField}
        for fid, cls in expected.items():
            self.assertIsInstance(f.fields[f"f_{fid}"], cls)
        self.assertIsInstance(f.fields[f"f_{AREA}"].widget, forms.Textarea)
        self.assertEqual(f.fields[f"f_{TEXT}"].label, "Orsak")
        self.assertEqual(f.fields[f"f_{TEXT}"].help_text, "hjälp 1")

    def test_required_enforced(self):
        F = build_form(SNAP)
        self.assertFalse(F(data={}).is_valid())
        self.assertTrue(F(data={f"f_{TEXT}": "Synnedsättning"}).is_valid())

    def test_choice_rejects_unknown_value(self):
        F = build_form(SNAP)
        self.assertFalse(F(data={f"f_{TEXT}": "x", f"f_{CHOICE}": "Båda"}).is_valid())

    def test_empty_template_builds(self):
        self.assertTrue(build_form({"template_id": 1, "name": "x", "sections": []})(data={}).is_valid())

    def test_choice_with_no_choices_builds(self):
        snap = {"template_id": 1, "name": "x", "sections": [
            {"heading": "h", "fields": [_f(9, "choice", "c")]}]}
        self.assertTrue(build_form(snap)(data={}).is_valid())

    def test_gif_rejected_by_form(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buf, format="GIF")
        form = build_form(SNAP)(data={f"f_{TEXT}": "x"},
                                files={f"f_{IMAGE}": SimpleUploadedFile("a.gif", buf.getvalue(), "image/gif")})
        self.assertFalse(form.is_valid())
        self.assertIn(f"f_{IMAGE}", form.errors)

    @override_settings(FILES_MAX_UPLOAD_SIZE=10)
    def test_too_large_image_rejected_by_form(self):
        form = build_form(SNAP)(data={f"f_{TEXT}": "x"}, files={f"f_{IMAGE}": tiny_png_upload()})
        self.assertFalse(form.is_valid())

    def test_choice_field_without_choices_rejected_in_builder(self):
        from .forms import FieldForm

        form = FieldForm(data={"order": 1, "kind": "choice", "label": "Öga", "help_text": "", "choices": ""})
        self.assertFalse(form.is_valid())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class SaveAnswersTests(RemissFixture):
    def test_answers_saved(self):
        form = build_form(SNAP)(
            data={f"f_{TEXT}": "Synnedsättning", f"f_{CHOICE}": "Höger", f"f_{CHECK}": "on",
                  f"f_{DATE}": "2026-12-02"},
            files={f"f_{IMAGE}": tiny_png_upload()},
        )
        self.assertTrue(form.is_valid(), form.errors)
        ans = save_answers(form, remiss=self.remiss, user=self.lakare)
        att = Attachment.objects.get(pk=ans[str(IMAGE)])
        self.assertEqual((att.kind, att.filename, att.attached_by, att.remiss),
                         ("image", "p.png", self.lakare, self.remiss))
        self.assertEqual(ans[str(DATE)], "2026-12-02")
        self.assertEqual(ans[str(TEXT)], "Synnedsättning")
        self.assertIs(ans[str(CHECK)], True)

    def test_empty_optional_image_omitted(self):
        form = build_form(SNAP)(data={f"f_{TEXT}": "x"})
        self.assertTrue(form.is_valid(), form.errors)
        ans = save_answers(form, remiss=self.remiss, user=self.lakare)
        self.assertNotIn(str(IMAGE), ans)
        self.assertFalse(Attachment.objects.exists())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FilledTagTests(RemissFixture):
    def render(self, svar, remiss=None):
        remiss = remiss or self.remiss
        remiss.mall_data = {"mall": SNAP, "svar": svar}
        return render_filled(remiss)

    def test_shows_labels_and_values(self):
        html = self.render({str(TEXT): "Synnedsättning", str(CHECK): False})
        for text in ("Patient", "Orsak", "Synnedsättning", "Nej"):
            self.assertIn(text, html)

    def test_missing_answer_shows_dash(self):
        self.assertIn("–", self.render({}))

    def test_empty_mall_data_renders(self):
        self.remiss.mall_data = {}
        self.assertNotIn("Orsak", render_filled(self.remiss))

    def test_values_are_escaped(self):
        self.assertNotIn("<script>", self.render({str(TEXT): "<script>alert(1)</script>"}))

    def test_image_of_other_remiss_not_shown(self):
        other = skicka_remiss(self.lakare, self.remiss.patient, self.utomstaende)
        foreign = attach(tiny_png_upload("hemlig.png"), remiss=other, kind="image")
        self.assertNotIn("hemlig.png", self.render({str(IMAGE): foreign.pk}))

    def test_image_of_own_remiss_shown(self):
        own = attach(tiny_png_upload("egen.png"), remiss=self.remiss, kind="image")
        self.assertIn("egen.png", self.render({str(IMAGE): own.pk}))

    def test_corrupt_or_non_int_image_answer_not_shown(self):
        own = attach(tiny_png_upload("egen.png"), remiss=self.remiss, kind="image")
        for bad in ("inte-ett-id", True, float(own.pk) + 0.9):
            self.assertNotIn("egen.png", self.render({str(IMAGE): bad}), bad)

    def test_non_image_attachment_not_shown_as_image(self):
        pdf = attach(ContentFile(b"%PDF-1.4", name="export.pdf"), remiss=self.remiss, kind="pdf")
        self.assertNotIn("export.pdf", self.render({str(IMAGE): pdf.pk}))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PdfTests(RemissFixture):
    def setUp(self):
        img = attach(tiny_png_upload(), remiss=self.remiss, attached_by=self.lakare, kind="image")
        self.remiss.mall_data = {"mall": SNAP, "svar": {
            str(TEXT): "Synnedsättning åäö", str(CHECK): True, str(IMAGE): img.pk}}

    def test_export_pdf_attaches_and_logs(self):
        att = export_pdf(self.remiss, user=self.lakare)
        with att.stored_file.file.open("rb") as fh:
            data = fh.read()
        self.assertEqual(data[:4], b"%PDF")
        self.assertIn(b"/Subtype /Image", data)  # fundusfotot bäddades in
        self.assertEqual((att.kind, att.filename), ("pdf", f"remiss-{self.remiss.pk}.pdf"))
        self.assertTrue(Aktivitet.objects.filter(
            remiss=self.remiss, handelse=H.PDF_EXPORTERAD, anvandare=self.lakare).exists())

    def test_export_empty_template(self):
        self.remiss.mall_data = {}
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
