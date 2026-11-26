# Data model and storage

Update this doc in the same change as any behavior it describes.

## Where everything lives

Nothing is ever written next to the source, whether that is a PDF or the
images a project was built from. All state is under the
per-user app data directory (`config.app_data_dir()`):
`%LOCALAPPDATA%\ReWriteOCR` on Windows, `$XDG_DATA_HOME/ReWriteOCR` or
`~/.local/share/ReWriteOCR` on Linux. Override with the `REWRITEOCR_DATA_DIR`
environment variable (tests do this per-test via a conftest fixture).

| Path | Contents |
|---|---|
| `projects/` | `.ocrproj` sidecars, their `<stem>_figures/` folders, and for image projects a `<stem>_source/` folder holding the pages |
| `models/<model-id>/` | downloaded GGUF files, verified by SHA-256 |
| `profiles/` | saved region profiles (JSON) |
| `logs/` | rotating `rewriteocr.log` plus `llama-server.log` |
| `temp/` | engine scratch; stale entries cleaned at startup (`config.clean_stale_temp`) |
| `settings.json` | small key-value settings (`config.Settings`), including saved remote provider profiles. Never an API key: keys go to the OS credential store, see [SECURITY.md](SECURITY.md) |
| `license_acks.json` | per-model license acknowledgments |
| `manifest.json` | optional user-updated model manifest override |

## Sidecar (`core/sidecar.py`)

SQLite file per project, schema in `sidecar.DDL` (tables `project`, `pages`,
`regions`, `flags`, `figures`; spec section 4 is the field-level reference).
Key invariants:

- **One `SidecarDB` per thread.** Connections are `check_same_thread=True`;
  the worker job opens its own instance. WAL mode, `busy_timeout=5000`.
- **One transaction per page** (`write_page_result`: text + flags
  atomically), so a crash never loses completed pages.
- `edited_text` NULL means "use `extracted_text`"; re-extraction only
  clears it when `clear_edited=True` is passed explicitly, and the UI warns
  first.
- `model_id`/`model_revision` are stored per page for reproducible bug
  reports.
- `project.document_mode` is `prose` or `screenplay`. It selects which
  exporters the Export tab offers and turns on the screenplay classifier;
  it is set on the Import tab and changeable from Export, so a wrong pick
  is never a dead end. Nothing else in the pipeline reads it.
- Schema migrations key off `project.schema_version`
  (`constants.SCHEMA_VERSION`); forward-only, slotted in `check_schema`.
  Each step is guarded so a re-run is a no-op, and the stored version is
  bumped once at the end. **Schema 2** added `document_mode` and
  **schema 3** added `source_kind`; `project_info` reads both columns
  defensively because `check_schema` calls it before the migrations have
  run.
- **Schema 4** added the `egress_consent` table: one row per provider,
  host and model the user has agreed this project's scanned pages may be
  sent to. Extraction with a remote provider is refused without a matching
  row.
- A page read by a remote provider stores `engine_used` as
  `remote:<provider>@<host>` and `model_id` as the model the provider
  reports; `model_revision` is NULL, since a hosted model has none to pin.
- `project.source_kind` is `pdf` or `images`. It tells the Import tab which
  projects to offer for reopening; the pipeline does not read it, because
  `open_source` tells the two apart by whether the source path is a folder.

No per-line geometry is stored. Screenplay column positions are re-derived
from the source PDF at export time (`core/screenplay_geom.py`), which is why
`ExportJob` takes a `pdf_path`.

## Project file naming and lookup

`sidecar_path_for(pdf)` returns
`projects/<pdf-stem>-<sha1(abspath)[:10]>.ocrproj`: stable for the same
file path, collision-free for same-named PDFs in different folders.

`OpenProjectJob` resolves in this order:

1. The path-keyed sidecar. Stored `source_hash` match resumes; mismatch
   returns `hash_mismatch=True` and the UI offers read-only or discard.
2. A legacy sidecar next to the PDF (early builds wrote there): migrated
   into `projects/`, including the figures folder, with
   `rewrite_figure_prefix` fixing figure rows and Markdown image links to
   the renamed figures dir.
3. A content-hash scan over `projects/*.ocrproj`, which finds the project
   again after the PDF was moved or renamed.
4. Otherwise a fresh sidecar is created and triage runs.

`DiscardSidecarJob` removes the sidecar, its WAL/SHM journals, its figures
folder, and an image project's page folder.

## Image projects (`core/image_import.py`, `core/page_source.py`)

A project can be built from picked images instead of a PDF. `OpenImagesJob`
does it in this order:

1. `inspect_images` validates every file before anything is copied: at
   most `MAX_IMAGE_PAGES` (2000) files, each at most `MAX_IMAGE_FILE_BYTES`
   (100 MB) and `MAX_IMAGE_PIXELS` (256 megapixels, sized for a
   200-megapixel phone sensor), single-frame, and decodable by one of the
   allowed formats (JPEG, PNG, WebP, TIFF). The format is taken from the
   decoded file, never from its name, and only those decoders are tried.
2. The project's identity is `sequence_hash`: a SHA-256 over the per-file
   SHA-256 digests in page order. The same images in the same order resume
   the same project whatever name is typed; a different order is a
   different project.
3. A new project's pages are copied byte for byte to
   `projects/<stem>_source/p0001.<ext>`, `p0002.<ext>`, and so on, where
   the extension comes from the decoded format. The copy lands in a
   `.part` folder renamed into place at the end, so the page folder is
   complete or absent. The originals are never touched and are not needed
   again.
4. The sidecar is `projects/<slug>-<hash[:10]>.ocrproj`
   (`sidecar_path_for_images`). The slug is the typed name reduced to
   letters, digits, underscore and hyphen (`project_slug`), so a name
   cannot steer a path; the name itself is stored as `source_filename`.

`ImageSequenceSource` serves those pages through the same `PageSource`
protocol `PdfDocument` satisfies. Page order is file-name order. EXIF
orientation is applied on every decode, in one place. A page has no
trustworthy physical size (phone photos claim 72 DPI), so it is defined as
`IMAGE_PAGE_LONG_EDGE_IN` (11 inches) on its longest edge: a render at a
given DPI is the same pixel size whatever the camera resolution, and is
never larger than the stored image. Transparent pixels render as white.

`list_image_projects` and `ReopenImagesJob` reopen an image project from
its sidecar; a PDF project is reopened by opening its PDF.

## Figures

Extraction writes crops to `projects/<sidecar-stem>_figures/` and stores
paths relative to the sidecar's parent (`<dir-name>/<file>`), which is also
how Markdown references them. Export copies referenced figures to
`<output-stem>_figures/` beside the output file and rewrites the links, so
exports are self-contained (`pipeline/export_md.py`).

## Region profiles (`core/profiles.py`)

A saved region set independent of any document: JSON in `profiles/`,
containing the region rows plus name/description. Applying a profile
inserts its regions into the current project's sidecar.
