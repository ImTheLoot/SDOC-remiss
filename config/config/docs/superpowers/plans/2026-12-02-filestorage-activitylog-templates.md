# File storage, activity log and remiss templates — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Harden the existing `files` and `activitylog` apps, put them behind a shared `can_view` check with server-rendered views, and add a `remisstemplates` app (models, builder, dynamic form, PDF export).

**Architecture:** Three Django apps that expose plain service functions plus a few views and `{% include %}`-able partials. Every file and log access goes through `accounts.permissions.require_view`, which logs denials. Templates are snapshotted to JSON on the remiss; forms and PDFs are built from the snapshot.

**Tech Stack:** Python 3, Django 6.1.3, SQLite (dev), xhtml2pdf (+ Pillow).

**Spec:** `docs/superpowers/specs/2026-12-02-filestorage-activitylog-templates-design.md`

## Global Constraints

- Server-rendered Django templates only; no DRF, no JavaScript.
- `FILES_MAX_UPLOAD_SIZE` default `200 * 1024 * 1024` bytes.
- Allowed extensions: `pdf, jpg, jpeg, png, docx, txt` (case-insensitive).
- Inline display only for `image/jpeg`, `image/png`, `application/pdf`.
- MIME type from `mimetypes.guess_type(name)`, never from the client.
- `/media/` is never routed.
- Verbs: `delivered`, `opened`, `file.uploaded`, `file.downloaded`, `file.removed`, `file.missing`, `pdf.exported`, `access.denied`.
- `Event` is append-only in code: update and delete raise `RuntimeError`.
- Stand-in permission: `can_view(user, obj)` returns `user.is_authenticated and user.is_staff`.
- Test command: `.venv\Scripts\python manage.py test` from the repo root. Every test class touching files uses `@override_settings(MEDIA_ROOT=tempfile.mkdtemp())`.
- Remiss stand-in in tests: the teammates' remiss model doesn't exist yet. Use a saved `User` instance as the target and set `template_snapshot` / `answers` as plain attributes on it.

## Review Focus

1. **`next` pointing off-site on upload/remove** → must redirect to `/` instead (open redirect). Test in Task 3.
2. **Filename with odd case or path parts** (`"../../Journal.PDF"`) → accepted (extension check is case-insensitive), and the download filename is the basename `Journal.PDF`. Test in Task 2.
3. **Download of a removed attachment** → 404, not the file. Test in Task 3.
4. **Upload POST with no file** → page error / 400, not a 500. Test in Task 3.
5. **Template with no sections, or a choice field with empty choices** → `build_form` and `export_pdf` still work. Test in Tasks 6 and 7.

---

### Task 1: Environment and activity log hardening

**Files:**
- Modify: `requirements.txt` (add `xhtml2pdf`)
- Modify: `activitylog/models.py`, `activitylog/services.py`
- Test: `activitylog/tests.py`

**Interfaces:**
- Produces: constants `DELIVERED, OPENED, FILE_UPLOADED, FILE_DOWNLOADED, FILE_REMOVED, FILE_MISSING, PDF_EXPORTED, ACCESS_DENIED` in `activitylog/verbs.py` (one-line module); `log(actor, verb, target=None, **metadata) -> Event`; `mark_delivered(target, user) -> ReadReceipt`; `mark_opened(target, user) -> ReadReceipt`; `history(target)`; `receipts_for(target)` (signatures unchanged).

- [ ] **Step 1: Set up the venv**

Run: `python -m venv .venv` then `.venv\Scripts\python -m pip install -r requirements.txt` then `.venv\Scripts\python manage.py check`
Expected: `System check identified no issues`.

- [ ] **Step 2: Write the failing tests** in `activitylog/tests.py`

```python
class EventAppendOnlyTests(TestCase):
    def test_update_raises(self):
        e = log(None, DELIVERED)
        e.verb = "x"
        with self.assertRaises(RuntimeError):
            e.save()

    def test_delete_raises(self):
        with self.assertRaises(RuntimeError):
            log(None, DELIVERED).delete()

class ReceiptTests(TestCase):
    # target and user: one saved User each
    def test_mark_delivered_twice_logs_once(self):
        mark_delivered(self.target, self.user); mark_delivered(self.target, self.user)
        self.assertEqual(history(self.target).filter(verb=DELIVERED).count(), 1)

    def test_mark_opened_twice(self):
        r1 = mark_opened(self.target, self.user); first = r1.first_opened_at
        r2 = mark_opened(self.target, self.user)
        self.assertEqual(r2.open_count, 2)
        self.assertEqual(r2.first_opened_at, first)
```

- [ ] **Step 3: Run tests, verify they fail**

Run: `.venv\Scripts\python manage.py test activitylog`
Expected: FAIL (import error on `verbs`, then no `RuntimeError`).

- [ ] **Step 4: Implement**
- `activitylog/verbs.py` with the eight constants.
- `Event.save()`: raise `RuntimeError` if `self.pk` is set; `Event.delete()`: always raise.
- `mark_delivered`: log only inside the `delivered_at is None` branch.
- `mark_opened`: `ReadReceipt.objects.filter(pk=...).update(open_count=F("open_count") + 1)`, set `first_opened_at` with a filtered update (`first_opened_at__isnull=True`), then `refresh_from_db()` before returning.

- [ ] **Step 5: Run tests, verify they pass** — same command, expected `OK`.

- [ ] **Step 6: Commit** — `git add -A && git commit -m "feat(activitylog): append-only events, verb constants, race-safe receipts"`

---

### Task 2: Permissions and file services

**Files:**
- Create: `accounts/permissions.py`
- Modify: `files/models.py` (+ migration `files/migrations/0002_*.py`), `files/services.py`, `config/settings.py`
- Test: `files/tests.py`

**Interfaces:**
- Consumes: Task 1 `log`, verb constants.
- Produces:
  - `can_view(user, obj) -> bool`; `require_view(user, obj) -> None` (logs `ACCESS_DENIED` with `actor=user if authenticated else None`, `target=obj`, then raises `PermissionDenied`).
  - `store(uploaded_file, *, uploaded_by=None) -> StoredFile` (raises `django.core.exceptions.ValidationError`).
  - `attach(file_or_stored, *, to, attached_by=None, kind="", filename=None) -> Attachment` (logs `FILE_UPLOADED` with `filename=`).
  - `remove(attachment, *, by) -> None` (logs `FILE_REMOVED`).
  - `attachments_for(obj)` (unchanged).
  - `download_response(attachment, *, inline=False) -> FileResponse` (raises `Http404` and logs `FILE_MISSING` if the file is gone).
  - Model: `Attachment.filename: CharField(max_length=255)`; `StoredFile.original_name` removed.

- [ ] **Step 1: Write the failing tests** in `files/tests.py`

```python
@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class StoreTests(TestCase):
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

    def test_odd_name_accepted_and_basename_kept(self):           # Review Focus 2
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
        a.stored_file.file.delete(save=False)
        with self.assertRaises(Http404):
            download_response(a)
        self.assertTrue(history(self.target).filter(verb=FILE_MISSING).exists())

class PermissionTests(TestCase):
    def test_require_view_denies_and_logs(self):
        with self.assertRaises(PermissionDenied):
            require_view(self.non_staff, self.target)
        self.assertTrue(history(self.target).filter(verb=ACCESS_DENIED).exists())
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `.venv\Scripts\python manage.py test files`
Expected: FAIL (missing names / fields).

- [ ] **Step 3: Implement**
- `settings.py`: `FILES_MAX_UPLOAD_SIZE = 200 * 1024 * 1024`.
- Models: add `Attachment.filename` (`default=""` for the migration), remove `StoredFile.original_name`; run `makemigrations files` (no data migration — the dev DB has no real data). Update `files/admin.py` (`original_name` → drop from `StoredFile`, add `filename` to `Attachment`).
- `store`: `name = os.path.basename(name)` and assign it back to `uploaded_file.name` before saving (otherwise Django storage raises `SuspiciousFileOperation` on `../`); extension check via `os.path.splitext(name)[1].lower().lstrip(".")` against the allowlist; size check against `settings.FILES_MAX_UPLOAD_SIZE`; wrap the create in `transaction.atomic()` and on `IntegrityError` return `StoredFile.objects.get(sha256=digest)`.
- `attach`: `filename = filename or os.path.basename(getattr(f, "name", "") )`; for a `StoredFile` input, `filename` is required.
- `download_response`: `filename=attachment.filename`; `as_attachment = not (inline and mime in INLINE_TYPES)`; catch `FileNotFoundError` on open → log + `Http404`.

- [ ] **Step 4: Run tests, verify they pass** — same command, expected `OK`; also run `.venv\Scripts\python manage.py test` (all green).

- [ ] **Step 5: Commit** — `git commit -am "feat(files): validation, per-attachment filename, logging, can_view"` (add new files first).

---

### Task 3: File views and partial

**Files:**
- Create: `files/urls.py`, `files/templates/files/_attachments.html`
- Modify: `files/views.py`, `config/urls.py` (`path("files/", include("files.urls"))`)
- Test: `files/tests.py` (new class `FileViewTests`)

**Interfaces:**
- Consumes: Task 2 services and `require_view`.
- Produces: URL names `files:upload` (`<int:ct_id>/<int:obj_id>/`), `files:download` (`<int:att_id>/`), `files:remove` (`<int:att_id>/remove/`). Partial context: `{% include "files/_attachments.html" with obj=remiss %}` — it needs `obj` and loads `files_tags`; the simple tag `{% files_for obj as info %}` in `files/templatetags/files_tags.py` returns `{"attachments": attachments_for(obj), "ct_id": ContentType.objects.get_for_model(obj).pk}`.

- [ ] **Step 1: Write the failing tests**

```python
@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FileViewTests(TestCase):
    def test_download_non_staff_403_logged(self):
        self.client.force_login(self.non_staff)
        r = self.client.get(reverse("files:download", args=[self.att.pk]))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(history(self.target).filter(verb=ACCESS_DENIED).exists())

    def test_download_staff_ok_logged(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("files:download", args=[self.att.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(history(self.target).filter(verb=FILE_DOWNLOADED).exists())

    def test_inline_only_for_image_pdf(self):
        # self.png_att is .png, self.att is .txt
        self.client.force_login(self.staff)
        png = self.client.get(reverse("files:download", args=[self.png_att.pk]) + "?inline=1")
        txt = self.client.get(reverse("files:download", args=[self.att.pk]) + "?inline=1")
        self.assertTrue(png["Content-Disposition"].startswith("inline"))
        self.assertTrue(txt["Content-Disposition"].startswith("attachment"))

    def test_removed_attachment_404(self):                         # Review Focus 3
        remove(self.att, by=self.staff)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("files:download", args=[self.att.pk])).status_code, 404)

    def test_upload_offsite_next_redirects_home(self):             # Review Focus 1
        self.client.force_login(self.staff)
        r = self.client.post(self.upload_url + "?next=https://evil.example",
                             {"file": SimpleUploadedFile("a.txt", b"a")})
        self.assertEqual(r["Location"], "/")

    def test_upload_without_file_is_400(self):                     # Review Focus 4
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.upload_url, {}).status_code, 400)

    def test_upload_bad_extension_is_400_nothing_saved(self):
        self.client.force_login(self.staff)
        r = self.client.post(self.upload_url, {"file": SimpleUploadedFile("x.exe", b"x")})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(StoredFile.objects.filter(sha256=hashlib.sha256(b"x").hexdigest()).count(), 0)
```

- [ ] **Step 2: Run tests, verify they fail** — `.venv\Scripts\python manage.py test files.tests.FileViewTests`, expected FAIL (`NoReverseMatch`).

- [ ] **Step 3: Implement** in `files/views.py`, all `@login_required` + `@require_POST` where POST:
- `upload(request, ct_id, obj_id)`: resolve target via `ContentType.objects.get_for_id(ct_id).get_object_for_this_type(pk=obj_id)` (404 on miss); `require_view`; missing file or `ValidationError` → `HttpResponseBadRequest(message)`; `kind` from POST (optional).
- `download(request, att_id)`: `get_object_or_404(Attachment, pk=att_id, is_removed=False)`; `require_view(user, att.target)`; log `FILE_DOWNLOADED`; `download_response(att, inline=request.GET.get("inline") == "1")`.
- `remove_view(request, att_id)`: same lookup and check; `remove()`.
- Redirect helper: `next` if `url_has_allowed_host_and_scheme(next, {request.get_host()})` else `"/"`.
- Partial: a `<ul>` of attachments (link to `files:download`, inline link for images/PDF, remove form) and an upload form (`enctype="multipart/form-data"`, `{% csrf_token %}`, `next` = `request.get_full_path`).

- [ ] **Step 4: Run tests, verify they pass** — `.venv\Scripts\python manage.py test`, expected `OK`.

- [ ] **Step 5: Commit** — `git commit -m "feat(files): upload/download/remove views and attachments partial"`

---

### Task 4: Activity log views

**Files:**
- Create: `activitylog/urls.py`, `activitylog/templates/activitylog/_history.html`, `activitylog/templates/activitylog/log_list.html`, `activitylog/templatetags/activitylog_tags.py`
- Modify: `activitylog/views.py`, `config/urls.py` (`path("log/", include("activitylog.urls"))`)
- Test: `activitylog/tests.py` (class `LogViewTests`)

**Interfaces:**
- Consumes: `history`, `receipts_for`.
- Produces: URL name `activitylog:list`; inclusion tag `{% history_for obj %}` rendering `_history.html` (events: time, verb, actor; receipts: user, delivered_at, first_opened_at, open_count). The caller has already run `require_view`.

- [ ] **Step 1: Write the failing tests**

```python
class LogViewTests(TestCase):
    def test_list_requires_staff(self):
        self.client.force_login(self.non_staff)
        self.assertEqual(self.client.get(reverse("activitylog:list")).status_code, 403)

    def test_list_filters_by_verb(self):
        log(self.staff, OPENED); log(self.staff, DELIVERED)
        self.client.force_login(self.staff)
        r = self.client.get(reverse("activitylog:list"), {"verb": OPENED})
        self.assertEqual([e.verb for e in r.context["events"]], [OPENED])

    def test_history_tag_renders_receipts(self):
        mark_opened(self.target, self.staff)
        html = Template("{% load activitylog_tags %}{% history_for obj %}").render(Context({"obj": self.target}))
        self.assertIn(str(self.staff), html)
```

- [ ] **Step 2: Run tests, verify they fail** — `.venv\Scripts\python manage.py test activitylog`, FAIL.

- [ ] **Step 3: Implement** `log_list(request)`: 403 unless `is_staff`; filters from GET: `verb`, `actor` (user id), `date` (`created_at__date`); `select_related("actor", "content_type")`; first 200 rows (`# ponytail: no pagination; add Paginator when the log outgrows 200 rows per filter`).

- [ ] **Step 4: Run tests, verify they pass** — full suite `OK`.

- [ ] **Step 5: Commit** — `git commit -m "feat(activitylog): history partial and admin log list"`

---

### Task 5: `remisstemplates` models, snapshot and builder

**Files:**
- Create: app `remisstemplates` (`python manage.py startapp remisstemplates`), `remisstemplates/models.py`, `services.py`, `views.py`, `urls.py`, `forms.py`, templates `remisstemplates/template_list.html`, `template_edit.html`, `section_edit.html`
- Modify: `config/settings.py` (`INSTALLED_APPS += "remisstemplates"`), `config/urls.py` (`path("templates/", include("remisstemplates.urls"))`)
- Test: `remisstemplates/tests.py`

**Interfaces:**
- Produces:
  - Models `Template(unit_id = PositiveBigIntegerField(null=True, blank=True)` — `Unit` doesn't exist yet; comment "becomes FK to Unit"`, name, is_active=True, created_at)`; `Section(template, order, heading)`; `Field(section, order, kind, label, help_text, required=False, choices=JSONField(default=list))`. `Field.Kind` TextChoices: `text, textarea, choice, checkbox, date, image`. All ordered by `("order", "id")`.
  - `snapshot(template) -> dict` shaped:
    `{"template_id": int, "name": str, "sections": [{"heading": str, "fields": [{"id": int, "kind": str, "label": str, "help_text": str, "required": bool, "choices": list[str]}]}]}`
  - URL names `remisstemplates:list`, `:edit` (`<int:pk>/`), `:section` (`<int:pk>/sections/<int:sid>/`), `:new` (`new/`).

- [ ] **Step 1: Write the failing tests**

```python
class SnapshotTests(TestCase):
    def test_snapshot_shape_and_order(self):
        t = Template.objects.create(name="Optiker")
        s = Section.objects.create(template=t, order=1, heading="Syn")
        Field.objects.create(section=s, order=2, kind="text", label="B")
        Field.objects.create(section=s, order=1, kind="image", label="A", required=True)
        snap = snapshot(t)
        self.assertEqual([f["label"] for f in snap["sections"][0]["fields"]], ["A", "B"])
        self.assertTrue(snap["sections"][0]["fields"][0]["required"])

    def test_snapshot_unchanged_after_edit(self):
        snap = snapshot(self.t); Field.objects.update(label="changed")
        self.assertNotIn("changed", json.dumps(snap))

class BuilderViewTests(TestCase):
    def test_builder_403_for_non_staff(self):
        self.client.force_login(self.non_staff)
        for url in (reverse("remisstemplates:list"), reverse("remisstemplates:edit", args=[self.t.pk])):
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_add_field_via_section_formset(self):
        # POST management form + one field row to remisstemplates:section → Field count 1, redirect 302
```

- [ ] **Step 2: Run tests, verify they fail** — `.venv\Scripts\python manage.py test remisstemplates`.

- [ ] **Step 3: Implement**
- Models + `makemigrations remisstemplates`.
- `snapshot`: plain dict build from `template.sections.prefetch_related("fields")`.
- Builder: a `staff_required` decorator (403 unless `is_staff`). `template_edit` uses a `ModelForm` for name/is_active and `inlineformset_factory(Template, Section, fields=("order","heading"), extra=1, can_delete=True)`; links to each section page. `section_edit` uses `inlineformset_factory(Section, Field, fields=("order","kind","label","help_text","required","choices"), extra=1, can_delete=True)`. `choices` entered as one per line: a `forms.CharField(widget=Textarea)` on the field form that splits lines into the JSON list in `clean_choices`.
- Templates: plain forms, `{% csrf_token %}`, no JS.

- [ ] **Step 4: Run tests, verify they pass** — full suite `OK`.

- [ ] **Step 5: Commit** — `git commit -m "feat(remisstemplates): models, snapshot and builder"`

---

### Task 6: Dynamic form, answers and read-only partial

**Files:**
- Modify: `remisstemplates/services.py`
- Create: `remisstemplates/templates/remisstemplates/_filled.html`, `remisstemplates/templatetags/remisstemplates_tags.py`
- Test: `remisstemplates/tests.py` (classes `BuildFormTests`, `FilledPartialTests`)

**Interfaces:**
- Consumes: Task 5 `snapshot` shape; Task 2 `attach`.
- Produces:
  - `build_form(snapshot: dict) -> type[forms.Form]`, field names `f"f_{id}"`. Mapping: text → `CharField`, textarea → `CharField(widget=Textarea)`, choice → `ChoiceField(choices=[(c, c) for c in choices])`, checkbox → `BooleanField(required=required)`, date → `DateField`, image → `ImageField`. All get `label`, `help_text`, `required`.
  - `save_answers(form, *, remiss, user) -> dict[str, Any]` keyed by `str(field_id)`; images → `attach(file, to=remiss, attached_by=user, kind="image").pk`; dates → `isoformat()`; empty optional image → omitted.
  - Inclusion tag `{% filled snapshot answers %}` → `_filled.html`: per section a heading and a `<table>` label/value; image answers rendered as `<img src="{% url 'files:download' id %}?inline=1">` (screen) — the PDF path overrides via a `pdf=True` context flag that renders `file://` paths instead; missing answer → "–".

- [ ] **Step 1: Write the failing tests**

```python
class BuildFormTests(TestCase):
    def test_field_types_and_required(self):
        F = build_form(self.snap)   # snap has one field of each kind; text is required
        f = F()
        self.assertIsInstance(f.fields[f"f_{self.text_id}"], forms.CharField)
        self.assertIsInstance(f.fields[f"f_{self.image_id}"], forms.ImageField)
        self.assertFalse(F(data={}).is_valid())

    def test_empty_template_builds(self):                           # Review Focus 5
        self.assertTrue(build_form({"template_id": 1, "name": "x", "sections": []})(data={}).is_valid())

    def test_choice_with_no_choices_builds(self):                   # Review Focus 5
        snap = {"template_id": 1, "name": "x", "sections": [{"heading": "h", "fields": [
            {"id": 9, "kind": "choice", "label": "c", "help_text": "", "required": False, "choices": []}]}]}
        self.assertTrue(build_form(snap)(data={}).is_valid())

@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class SaveAnswersTests(TestCase):
    def test_image_stored_as_attachment_id_and_date_iso(self):
        form = build_form(self.snap)(data={...}, files={f"f_{self.image_id}": tiny_png_upload()})
        self.assertTrue(form.is_valid(), form.errors)
        ans = save_answers(form, remiss=self.target, user=self.user)
        self.assertEqual(Attachment.objects.get(pk=ans[str(self.image_id)]).kind, "image")
        self.assertEqual(ans[str(self.date_id)], "2026-12-02")

class FilledPartialTests(TestCase):
    def test_missing_answer_shows_dash(self):
        html = Template("{% load remisstemplates_tags %}{% filled snap answers %}").render(
            Context({"snap": self.snap, "answers": {}}))
        self.assertIn("–", html)
```

`tiny_png_upload()` is a test helper: a 1×1 PNG created with Pillow into `BytesIO`, wrapped in `SimpleUploadedFile("p.png", ..., "image/png")`.

- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement** per the Interfaces block.
- [ ] **Step 4: Run tests, verify they pass** — full suite `OK`.
- [ ] **Step 5: Commit** — `git commit -m "feat(remisstemplates): dynamic form, answers and filled partial"`

---

### Task 7: PDF export

**Files:**
- Create: `remisstemplates/pdf.py`, `remisstemplates/templates/remisstemplates/pdf.html`
- Test: `remisstemplates/tests.py` (class `PdfTests`)

**Interfaces:**
- Consumes: `_filled.html` via `{% filled snapshot answers pdf=True %}`; `attach`, `log`, `PDF_EXPORTED`.
- Produces: `export_pdf(remiss, *, user) -> Attachment` reading `remiss.template_snapshot` and `remiss.answers`; filename `f"remiss-{remiss.pk}.pdf"`, `kind="pdf"`. Raises `RuntimeError("PDF render failed")` when `pisa.CreatePDF(...).err` is non-zero; nothing attached or logged in that case.

- [ ] **Step 1: Write the failing tests**

```python
@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PdfTests(TestCase):
    def test_export_pdf_attaches_and_logs(self):
        self.target.template_snapshot, self.target.answers = self.snap, self.answers_with_image
        att = export_pdf(self.target, user=self.user)
        with att.stored_file.file.open("rb") as fh:
            self.assertEqual(fh.read(4), b"%PDF")
        self.assertTrue(history(self.target).filter(verb=PDF_EXPORTED).exists())

    def test_export_empty_template(self):                           # Review Focus 5
        self.target.template_snapshot = {"template_id": 1, "name": "x", "sections": []}
        self.target.answers = {}
        self.assertEqual(export_pdf(self.target, user=self.user).kind, "pdf")

    def test_render_error_attaches_nothing(self):
        with mock.patch("remisstemplates.pdf.pisa.CreatePDF", return_value=SimpleNamespace(err=1)):
            with self.assertRaises(RuntimeError):
                export_pdf(self.target, user=self.user)
        self.assertFalse(attachments_for(self.target).filter(kind="pdf").exists())
```

- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement**: `render_to_string("remisstemplates/pdf.html", ...)` → `pisa.CreatePDF(html, dest=BytesIO(), link_callback=...)`; the `link_callback` maps `file://` URIs to local paths and refuses anything outside `MEDIA_ROOT`. On success: `attach(ContentFile(bytes, name=...), to=remiss, attached_by=user, kind="pdf")`, then `log(user, PDF_EXPORTED, target=remiss, attachment=att.pk)`.
- [ ] **Step 4: Run tests, verify they pass** — full suite `OK`.
- [ ] **Step 5: Commit** — `git commit -m "feat(remisstemplates): PDF export via xhtml2pdf"`

---

### Task 8: Smoke test update and final check

**Files:**
- Modify: `files/management/commands/smoke_test.py`

- [ ] **Step 1:** Update to the new API: `attach(..., filename=...)`, verb constants, and add one `export_pdf` call on a template with one text field.
- [ ] **Step 2:** Run `.venv\Scripts\python manage.py migrate` then `.venv\Scripts\python manage.py smoke_test`. Expected: prints `OK`, events include `file.uploaded`, `delivered`, `opened`, `pdf.exported`.
- [ ] **Step 3:** Run `.venv\Scripts\python manage.py test` and `.venv\Scripts\python manage.py makemigrations --check --dry-run`. Expected: all `OK`, `No changes detected`.
- [ ] **Step 4: Commit** — `git commit -am "chore: update smoke test to new files/log/template API"`
