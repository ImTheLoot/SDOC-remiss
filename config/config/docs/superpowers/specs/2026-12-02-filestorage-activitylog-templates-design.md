# File storage, activity log and remiss templates — design

Date: 2026-12-02
Scope: the backend boxes "Activity log" and "Files, templates and PDF" from the team plan, plus the
server-rendered views/partials for them. Frontend is Django templates (no DRF).

## 1. Apps and ownership

| App | Purpose | Depends on |
|---|---|---|
| `files` (exists) | Store, attach, serve and remove files | `accounts.permissions`, `activitylog` |
| `activitylog` (exists) | Append-only events and read receipts | — |
| `remisstemplates` (new) | Template model, builder, dynamic form, PDF export | `files`, `activitylog` |

Shared contract: `accounts/permissions.py` exposes `can_view(user, obj) -> bool`. Every file and log
access goes through it. Until the teammates implement the real rules it returns `user.is_staff`.

Dependencies on teammates:
- A `Unit` model (referenced by `Template.unit`). Until it exists, `Template.unit` is nullable.
- The remiss model stores two JSON fields: `template_snapshot` and `answers`.

## 2. Data model

### files
- `StoredFile`: content only — `file`, `mime_type`, `size`, `sha256` (unique), `uploaded_by`, `uploaded_at`.
  `original_name` is removed.
- `Attachment`: gains `filename` (the name this uploader gave the file). Downloads use it.
  Existing fields unchanged: `stored_file`, generic target, `kind`, `attached_by`, `attached_at`, `is_removed`.

### activitylog
- `Event.save()` raises `RuntimeError` if `self.pk` is set; `Event.delete()` always raises `RuntimeError`.
- Verbs are module constants: `DELIVERED = "delivered"`, `OPENED = "opened"`, `FILE_UPLOADED = "file.uploaded"`,
  `FILE_DOWNLOADED = "file.downloaded"`, `FILE_REMOVED = "file.removed"`, `FILE_MISSING = "file.missing"`,
  `PDF_EXPORTED = "pdf.exported"`, `ACCESS_DENIED = "access.denied"`. The target's content type says what
  the event concerns, so verbs carry no `remiss.` prefix.
- `ReadReceipt` unchanged.

### remisstemplates
```
Template  unit -> Unit (nullable for now), name, is_active, created_at
Section   template -> Template (CASCADE), order, heading
Field     section -> Section (CASCADE), order, kind, label, help_text,
          required, choices (JSON list; only used when kind == "choice")
          kind in: text | textarea | choice | checkbox | date | image
```
- `snapshot(template) -> dict`: the full template (sections, fields, their ids) as JSON. Stored on the
  remiss at creation; later template edits never affect existing remisser.
- `answers` is a dict keyed by field id (as string). Dates are ISO strings; image answers are `Attachment` ids.

## 3. Services and views

### files
Services (`files/services.py`):
- `store(uploaded_file, *, uploaded_by)`: validates size (`settings.FILES_MAX_UPLOAD_SIZE`, default
  200 MB) and extension (allowlist: pdf, jpg, jpeg, png, docx, txt); raises `ValidationError` otherwise.
  MIME type comes from `mimetypes.guess_type(name)`, never from the client. Dedups on sha256; on a
  concurrent `IntegrityError` it fetches and returns the existing row.
- `attach(file_or_stored, *, to, attached_by, kind, filename=None)`: creates the `Attachment` with
  `filename` (defaults to the upload's name); logs `file.uploaded`.
- `attachments_for(obj)`: unchanged.
- `remove(attachment, *, by)`: soft-delete and log `file.removed`.
- `download_response(attachment, *, inline=False)`: streams. `inline` is honoured only for
  `image/jpeg`, `image/png`, `application/pdf`.

Views (`files/urls.py`, included at `/files/`):
| URL | Behaviour |
|---|---|
| `POST upload/<ct_id>/<obj_id>/` | `can_view(user, target)` → `attach()` → redirect to `next` |
| `GET <att_id>/` | `can_view(user, att.target)` → log `file.downloaded` → stream; `?inline=1` for images/PDF |
| `POST <att_id>/remove/` | `can_view` → `remove()` → redirect |

Partial `files/_attachments.html`: list with download links and an upload form.
`/media/` is never routed; files are reachable only through the download view.

### activitylog
- `mark_delivered`: logs `delivered` only when it sets `delivered_at` for the first time.
- `mark_opened`: increments `open_count` with `F("open_count") + 1`.
- Partial `activitylog/_history.html`: events and receipts for one object; caller must have passed `can_view`.
- `GET /log/`: global log, filter by verb, actor, date; requires `is_staff` (unit scoping waits on `Unit`).

### remisstemplates
Builder (admins only, `is_staff` for now; plain formsets, no JS):
| URL | Behaviour |
|---|---|
| `/templates/` | list templates, "new" button |
| `/templates/<id>/` | edit name/active + formset of sections (heading, order) |
| `/templates/<id>/sections/<sid>/` | formset of fields (kind, label, help_text, required, choices, order) |

Services (`remisstemplates/services.py`):
- `snapshot(template) -> dict`.
- `build_form(snapshot) -> type[forms.Form]`: text → `CharField`, textarea → `CharField(Textarea)`,
  choice → `ChoiceField`, checkbox → `BooleanField(required=False unless required)`, date → `DateField`,
  image → `ImageField`. Field names are `f_<field_id>`; label, help text and required come from the snapshot.
- `save_answers(form, *, remiss, user) -> dict`: images go through `files.attach(kind="image", to=remiss)`
  and their attachment id is stored; dates as ISO strings. Returns the answers dict (caller saves it on the remiss).
- `export_pdf(remiss, *, user) -> Attachment`: renders `remisstemplates/pdf.html` (wraps `_filled.html`)
  with xhtml2pdf, resolving image attachments to local paths via `link_callback`; attaches the bytes with
  `kind="pdf"`; logs `pdf.exported`. Raises on render errors, attaching and logging nothing.

Partial `remisstemplates/_filled.html`: read-only rendering of snapshot + answers; shows "–" for a field
with no answer.

## 4. Error handling

| Situation | Behaviour |
|---|---|
| File too large / bad extension | `ValidationError` shown on the page; nothing saved |
| Concurrent identical upload | `IntegrityError` caught; existing `StoredFile` reused |
| `can_view` false | `PermissionDenied` (403) and `access.denied` logged with user and target |
| Attachment row but file missing on disk | `Http404` and `file.missing` logged |
| Update/delete on `Event` | `RuntimeError` |
| Answers missing a field | rendered as "–" |
| xhtml2pdf error | `export_pdf` raises; no attachment, no event |

## 5. Tests

Django `TestCase` with a temporary `MEDIA_ROOT`.

- files: identical content twice → 1 `StoredFile`, 2 `Attachment`s with own filenames; too large and
  bad extension rejected; download 403 + `access.denied` for non-staff, 200 + `file.downloaded` for staff;
  `?inline=1` inline only for image/PDF; removed attachment absent from `attachments_for`.
- activitylog: `Event` update/delete raises; `mark_delivered` twice → one event; `mark_opened` twice →
  `open_count == 2`, `first_opened_at` unchanged.
- remisstemplates: snapshot unchanged after editing template; `build_form` field types and required;
  `save_answers` stores image as attachment id; `export_pdf` bytes start with `%PDF` and `pdf.exported`
  logged; builder pages 403 for non-staff.
- `smoke_test` command updated to the new verbs and `filename`.

## 6. Dependencies

`requirements.txt` adds `xhtml2pdf` (brings Pillow, needed by `ImageField`).

## 7. Known gaps (out of scope)

- Virus scanning of uploads, encryption at rest, object storage (S3/MinIO).
- Unit-scoped admin log and builder (needs `Unit`).
- "Unwatched inbox" detection (inboxes belong to teammates; `history()` and receipts provide the data).
- Real `can_view` rules (teammates replace the stand-in).

## 8. Operational rules (added after review)

- Users who appear in the activity log cannot be deleted (`Event.actor` is `on_delete=PROTECT`);
  deactivate them (`is_active=False`) instead. Django admin shows "cannot delete" for such users.
- `remove_stale_contenttypes` refuses to remove a content type that has logged events
  (`Event.content_type` is `PROTECT`).
- Uploads via `files:upload` only accept targets listed in `settings.FILES_UPLOAD_TARGETS`
  (`"app_label.model"`, empty by default; add the remiss model there). Clients may only set
  `kind` to `""`, `journal` or `bilaga`; `image` and `pdf` are set by our own code.
- Image answers are rendered with `{% filled snapshot answers remiss %}` and only resolve to
  `kind="image"` attachments on that same remiss.
