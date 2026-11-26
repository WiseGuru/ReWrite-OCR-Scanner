# Roadmap: feature, triage and security items

Standing register of **requested but unbuilt** work, with the date each item
was requested and the version it shipped in. It is the durable record of
*what was asked for and what happened to it*, including items deliberately
declined.

Three kinds of item, **numbered separately** because the number is what
every cross-reference in the repo cites. Numbers are never reused or
renumbered, even when a row is struck.

- **FR-n, feature request.** Something the app does not do. The open
  question is *whether to build it*; the section below the tables holds the
  sizing, the traps and the options.
- **TR-n, triage request.** Shipped behavior is wrong **and the cause is
  not yet known**. The open question is *what is actually happening*. A TR
  closes when it is diagnosed: into a fix, into an FR when the answer is
  "we never built that", or into a decline with the mechanism written down.
- **S-n, security finding.** A way this app could expose user data or
  secrets. The open question is *what to do about the risk*; a finding can
  close as **Accepted** with the reason recorded.

Scope boundaries:

- **Not the in-flight plan.** Designed, in-progress work lives in its own
  doc and is deleted when it lands. This file survives the whole project.
- **Not a bug list.** A defect whose cause is known is fixed, not filed.
- **Not the as-built truth.** Shipped behavior is documented in the
  subsystem docs under [docs/](docs/); a row keeps only the request, the
  date and the version.
- **Not the closed detail.** Closed rows stay (this file indexes every
  number) but their sections move verbatim to
  [docs/closed/](docs/closed/), routed by
  [docs/CLOSED_ITEMS.md](docs/CLOSED_ITEMS.md). Reading this file top to
  bottom is reading the open work.

How to file, close, and grade severity: see the closing rules in
[docs/CLOSED_ITEMS.md](docs/CLOSED_ITEMS.md) and the queue in
[docs/roadmap-priorities.md](docs/roadmap-priorities.md). Closing a TR
records the **mechanism**, not just the fix. Severity: **High** is user
data or a credential leaving the machine in ordinary use; **Medium** is the
same under unusual conditions, or a missing control with no exposure
today; **Low** is nuisance or already-public exposure. A release gate
reads "no open High".

Current version: **0.1.0**.

## Feature requests, open: in progress or unbuilt

| # | Request | Requested | State |
|---|---------|-----------|-------|
| FR-1 | Native Linux packaging: Flatpak, then .deb/.rpm | 2026-08-19 | Deferred until near the full release, per owner |
| FR-2 | Lower the Linux glibc floor (build on the oldest available runner) | 2026-08-19 | Awaiting owner decision on target distros |
| FR-3 | Screenplay exporters: Fountain, Final Draft (.fdx), styled DOCX | 2026-08-24 | Built and unit-tested; awaiting the manual pass in real Final Draft and Word |
| FR-4 | Per-line geometry on scanned pages, for the screenplay classifier | 2026-08-24 | Unbuilt. Sized below; born-digital geometry shipped with FR-3 |
| FR-6 | Photo import: a project built from several images instead of a PDF | 2026-11-26 | Desktop side built and tested, not yet committed. Remaining: the manual pass with real phone photos |
| FR-7 | Remote OCR providers with the user's own key (BYOK): OpenAI-compatible URL, Anthropic, Mistral OCR | 2026-11-26 | Desktop side built and tested with its controls, not yet committed. Remaining: a run against each real service, and the packaged-app key check |
| FR-8 | Shared conformance suite: pure-logic tests as JSON fixtures both the Python and Kotlin suites run | 2026-11-26 | Unbuilt. Designed below; follows FR-6 and FR-7 so the fixtures record final behavior |
| FR-9 | Android app: native Kotlin, full parity with desktop | 2026-11-26 | Unbuilt. Starts with a feasibility spike on a real device; sized below |

## Feature requests, closed: shipped, resolved or declined

Every Request link points into [docs/closed/](docs/closed/).

| # | Request | Requested | Outcome | Closed | Version |
|---|---------|-----------|---------|--------|---------|
| FR-5 | [FDX `&lt;DualDialogue&gt;` wrapper](docs/closed/fr-5.md) | 2026-08-24 | Shipped: shape confirmed from owner-supplied samples cross-checked against an importer that reads real Final Draft output, and pinned against a reference file in `tests/data/fdx/` | 2026-08-24 | 0.1.0 |

## Triage requests, open: reported, cause unknown

| # | Report | Reported | State |
|---|--------|----------|-------|

## Triage requests, closed: diagnosed

| # | Report | Reported | Outcome | Closed | Version |
|---|--------|----------|---------|--------|---------|
| TR-1 | [Tab pages intermittently paint on top of each other ("crushed/jumbled text") after opening a fresh PDF](docs/closed/tr-1.md) | 2026-08-19 | Fixed: four contributing defects on the import path removed and a single-visible-page invariant enforced and logged. Trigger never reproduced; closed on a traced interactive confirmation pass | 2026-08-19 | 0.1.0 |

## Security findings, open: exposed or unmitigated

| # | Finding | Severity | Found | State |
|---|---------|----------|-------|-------|
| S-1 | A provider API key stored on desktop could be read from disk, logs or error text | High | 2026-11-26 | Control built and unit-tested on desktop, not yet committed. Close once it ships |
| S-2 | A provider API key stored on Android could be read from app storage or a backup | High | 2026-11-26 | Not exposed today: arrives with FR-9. Control designed below |
| S-3 | A user-supplied provider URL could send a key or pages in cleartext, or to an unintended host | High | 2026-11-26 | Control built and unit-tested on desktop, not yet committed. Close once it ships |
| S-4 | An HTTP redirect from a provider could carry the API key to another host | High | 2026-11-26 | Control built and unit-tested on desktop, not yet committed. Close once it ships |
| S-5 | Page images could leave the machine without the user knowing which provider receives them | High | 2026-11-26 | Control built and unit-tested on desktop, not yet committed. Close once it ships |
| S-6 | A crafted PDF or image could exhaust memory or corrupt a native decoder | Medium | 2026-11-26 | Image side controlled (caps, decoder allowlist), not yet committed. PDFs are still opened with no size, page or pixel cap |
| S-7 | Model output could force a huge allocation or break an export | Medium | 2026-11-26 | Control built and unit-tested, not yet committed: spans capped, XML-invalid characters stripped. Close once it ships |
| S-8 | A provider response could exhaust memory or hang a run | Medium | 2026-11-26 | Control built and unit-tested on desktop, not yet committed. Close once it ships |
| S-9 | Page text could be written to the log file | Medium | 2026-11-26 | Control built and unit-tested, not yet committed: the VLM engine no longer quotes a response body. Close once it ships |
| S-10 | Android backup or device transfer could copy documents and keys off the device | Medium | 2026-11-26 | Not exposed today: arrives with FR-9. Control designed below |
| S-11 | Android could send pages over cleartext HTTP to a non-local host | Medium | 2026-11-26 | Not exposed today: arrives with FR-9. Control designed below |
| S-12 | Another Android app could reach an internal component or read an exported file | Medium | 2026-11-26 | Not exposed today: arrives with FR-9. Control designed below |

## Security findings, closed: fixed, accepted or declined

| # | Finding | Severity | Found | Outcome | Closed | Version |
|---|---------|----------|-------|---------|--------|---------|

---

## FR-3: screenplay exporters

**Request**: make the tool useful to actors, directors and screenwriters by
exporting a script as a script. Fountain first (open spec, whole ecosystem
reads it), Final Draft second (what the industry opens files in), styled
DOCX third (how stage plays circulate, since theatre has no interchange
standard).

**The part that was not obvious**: the serializers are small. The
classification step under them is the work. Fountain and FDX both need to
know that one block is a Character cue and the next is Dialogue, and nothing
upstream records that. As-built behavior is in
[docs/PIPELINE.md](docs/PIPELINE.md).

**The geometry gap, found during sizing.** The original sizing assumed
coordinates were already available internally. They are, for one of the two
extraction paths:

- Born-digital pages have a normalized box per character from
  `pdf_io.page_glyphs`. Real geometry, already computed, and previously
  discarded before export.
- Scanned pages have none. The VLM returns free-form Markdown, the manifest
  declares `bbox_output: false`, and `PageResult` is
  `(markdown, engine_id, duration_s)`, so the engine return type could not
  carry boxes even if an engine produced them. Tesseract parses TSV line
  boxes and already runs on every scanned page for the disagreement flag,
  but it discards the text column and is never aligned to the VLM's output.

FR-3 therefore takes the geometry where it is free (born-digital,
re-derived at export time from the source PDF, no schema change) and FR-4
carries the rest.

**Options considered and rejected**, so they are not re-proposed:

- **Make the element stream the canonical intermediate** and re-derive
  Markdown from it. Rejected: that makes screenplay classification a hard
  dependency of ordinary Markdown export, for the 99% of documents that are
  not screenplays. The stream is an ephemeral export-time projection
  instead, which keeps the spec's one-stored-representation rule intact.
- **Write indentation into the Markdown blob** so the classifier could read
  columns off the stored text. Rejected: a four-space leading indent is a
  code block in CommonMark, `normalize_markdown` preserves leading indent,
  and the prose DOCX renderer would silently set every dialogue line in
  Consolas 9pt. Geometry travels as a side channel keyed to line index.
- **A bundled .docx template** for the screenplay styles. Rejected: a binary
  no diff can review, no test can assert against, and that has to be
  regenerated by hand in Word whenever an indent changes. The styles are
  built programmatically from one table.
- **Pandoc** for format conversion. Not available: GPL, and banned by the
  license gate.

**FDX shapes that had no verified sample at first cut**: the
`<DualDialogue>` wrapper, closed as [FR-5](docs/closed/fr-5.md), and
`<TitlePage>`, still open. Title fields are written as leading `General`
paragraphs, which Final Draft opens without complaint; the real element is a
`HeaderAndFooter` plus centered paragraphs carrying layout attributes, and
no export was available to pin it. Note there is **no official FDX XSD or
DTD**, so nothing can validate an FDX in the strict sense;
`tests/fdxcheck.py` is a structural checker, not a schema.

**Traps worth keeping**: `FADE IN:` is Action, not a Transition (a real
Final Draft export emits it that way, and Fountain's auto-detect only fires
on lines ending in `TO:`). `>` collides between Markdown blockquotes and
Fountain transitions, resolved on whether the rest of the line is uppercase.
PDFium's raw text order emits no blank lines at all, so every born-digital
page arrives unblanked and the classifier's blank-line cue test carries no
information there. `scripts/check_dashes.py` bans the em dash that
screenplay dialogue uses constantly, so fixture text is ASCII.

## FR-4: per-line geometry on scanned pages

**Request**: give the screenplay classifier column positions on scanned
pages, where it currently has none. Also the prerequisite for detecting
dual dialogue by x-range overlap.

**Sizing**: larger than all three exporters combined. It needs Tesseract's
`line_boxes` to retain the TSV text column, a fuzzy alignment of VLM output
lines onto Tesseract line boxes (unreliable in a way the born-digital
alignment is not, because the two sides do not share a source), a geometry
field on `PageResult` and so a change to the `OCREngine` return contract, a
persisted `page_lines` table with a `SCHEMA_VERSION` bump, and the render
scale recorded, since normalized-to-image and normalized-to-page-box differ
once `fit_to_longest_edge` and deskew have run.

**Evidence for priority**: compare classification of the same script
born-digital and scanned. The born-digital path already classifies correctly
from geometry; the scanned path falls back to lexical rules that handle
standard formatting but misread a line of uppercase action as a character
cue.

## FR-6: photo import

**Request**: build a project from several pictures (phone photos, scans
saved as images) instead of a PDF, on desktop and on Android.

**The part that was not obvious**: every pipeline entry point takes a
`pdf_path` and opens `core/pdf_io.PdfDocument` directly, and a sidecar is
named from the SHA-1 of the PDF's absolute path. An image project has no
single file, so identity, storage and reopening all need a new answer.

**Design**:

- A `PageSource` protocol in `core/page_source.py` that `PdfDocument`
  already satisfies, an `ImageSequenceSource` beside it, and one
  `open_source` factory replacing each direct `PdfDocument(...)` call.
- Images are copied into app data at import
  (`projects/<stem>_source/p0001.<ext>`). The originals are never touched,
  and a copy is the only option on Android, where a picked photo is a
  content URI that expires.
- Identity is content-keyed: the project hash is a SHA-256 over the
  per-image digests in page order, so the same photos in the same order
  reopen the same project.
- Triage classifies every image page as scanned without asking for a text
  layer.
- Image projects cannot be reopened by picking a file, so the Import tab
  gains a recent-projects list.

**Traps**: page size in points needs a DPI, and phone photos carry none
that means anything, so a page is defined as 11 inches on its longest edge
and a test pins that. EXIF orientation is applied on decode in one place;
the stored copy is byte for byte, which is what keeps the project hash
equal to a hash of the originals. The stored file extension comes from the
decoded image type, never from the display name.

**Built on desktop**: as-built behavior is in
[docs/DATA-MODEL.md](docs/DATA-MODEL.md). Pages follow file-name order; a
reorder step was left out because a rename does the same job.

**Out of scope for the first cut**: adding or reordering pages after import
(it changes the project hash), multi-frame TIFF, and HEIC on desktop, which
needs a codec dependency whose license has not been checked.

## FR-7: remote OCR providers with the user's own key

**Request**: let a user send scanned pages to a hosted model with their own
API key, on desktop and on Android. Three adapters: an OpenAI-compatible
base URL (which also reaches a llama-server on another machine), Anthropic
through the official SDK, and Mistral's dedicated OCR endpoint.

**Why it is more than an HTTP client**: the app promises that nothing leaves
the machine. This item changes that promise to "local by default", so every
path by which a key or a page can leave is filed as its own finding (S-1,
S-3, S-4, S-5, S-8), and the "no open High" release gate holds the feature
back until each control is in.

**Prerequisites, done first and useful on their own**:

- `pipeline/extract.py` constructs `LlamaServerManager` and finds Tesseract
  itself, and its crash handling restarts llama-server on CPU. Engines move
  behind an injected `EngineSet` built by `pipeline/engine_factory.py`, with
  a `recover` hook that remote engines leave empty.
- The `llama_server_path` and `tesseract_path` settings reach only the
  startup probe; extraction looks on PATH alone. The factory passes both.
- Per-page provenance is written only when the engine id starts with
  `vlm:`. Results carry their own model id instead.
- The scanned region path has no unit coverage. A fake engine test covers
  it before anything is moved.

**Design**: one `RemoteEngine` implementing `OCREngine`, with a transport
per provider. The engine owns everything that must behave identically
(size caps, the consent check, provenance, error mapping), and a transport
owns only the wire shape. Providers are described in a `providers` array in
`manifest.json`, separate from the local `models`, so `ModelSpec` keeps
requiring a pinned revision and hash.

**Options considered and rejected**, so they are not re-proposed:

- **One engine class per provider.** Rejected: the shared behavior is the
  security-relevant part, and three copies of it would drift.
- **Describing a remote provider as a `ModelSpec`.** Rejected: a hosted
  model has no revision, quant or mmproj to pin, and loosening those fields
  would weaken the rule that every local weight is verified by hash.
- **Calling Claude through the OpenAI-compatible adapter.** Rejected: the
  native Messages API reports refusals and truncation through `stop_reason`,
  which a compatibility layer hides.
- **A plaintext key file when no OS credential store exists.** Rejected: the
  key is held in memory for the session instead, with a visible notice.

**Traps**: an authentication failure must stop the run, not fail every page
in turn at one paid request each. A remote error must never reach the
CPU-restart path. `repeat_penalty` and `repeat_last_n` are llama.cpp
extensions that strict OpenAI-compatible servers reject.

**Dependencies this adds**: `anthropic` and `keyring`. Both trees are MIT,
BSD and Apache licensed and pass the license gate as it stands. The owner
agreed on 2026-11-26 to admit MPL-2.0 if the SDK needed `certifi`; the
current SDK does not, so the gate was not widened.

**Built on desktop**: as-built structure is in
[docs/ENGINES.md](docs/ENGINES.md) and the controls in
[docs/SECURITY.md](docs/SECURITY.md). Two things differ from the design
above. A page's provider and host are recorded inside `engine_used`
(`remote:<provider>@<host>`) instead of in new columns. And a profile for
a llama-server on the user's network does not send llama.cpp's repeat
penalty, so a small OCR model served that way runs with the server's own
default; a per-profile option for it is unbuilt.

**Not verified**: no request has been made to a real OpenAI, Anthropic or
Mistral endpoint. The adapters are tested against a local stub server and
a stub SDK client. Mistral's size limits and error bodies are not
documented, so its errors are classified by status code alone.

## FR-8: shared conformance suite

**Request**: keep the Python pipeline and the Kotlin port (FR-9) from
drifting apart.

**Design**: a top-level `conformance/` directory of JSON cases, each naming
a function, an input and the expected output. Python is the reference
implementation: a script records the expected values, CI regenerates them
and fails on any difference, and both the pytest suite and the Kotlin test
suite run every case. A behavior change on one side fails the other until
it is ported.

**What cannot be shared**: image resampling differs between Pillow and
Android's bitmap code, so those cases assert output dimensions only.

**Trap**: a Python string is a sequence of code points and a Kotlin string
is UTF-16, so `isalnum`, `lower()` and regex classes can disagree outside
the Basic Multilingual Plane. The fixtures include such text on purpose.

## FR-9: Android app

**Request**: the same workflow on a phone or tablet: import a PDF or
gallery photos, draw regions, extract locally or through FR-7, review,
export.

**Decisions taken with the owner on 2026-11-26**:

- **Native Kotlin, not the Python core embedded with Chaquopy.** Embedding
  would have shared one implementation, and its speed cost is negligible
  because model inference dominates and is native either way. It was
  declined for device reach: Python on Android is 64-bit only and needs a
  native wheel per ABI for PDFium, Pillow, numpy and lxml. FR-8 is the
  price of that choice.
- **Full parity in the first release**, including the region canvas.
- **Local models are the ones already in the manifest.** No Gemma variant.
- **Distributed as a signed APK on GitHub releases, built to Google Play's
  rules** so a Play listing can follow.

**Sizing**: roughly 4,000 lines of pipeline logic to port, a new Compose UI
for five screens and a touch canvas, and four native integrations. It lives
in this repo under `android/` because it needs `manifest.json` and the
FR-8 fixtures.

**Unknowns the spike must settle before any app code**:

- llama.cpp with a vision projector (the `mtmd` library) built for Android
  and running GLM-OCR on a real phone. The owner's other Android project
  vendors a llama.cpp copy without it, so this is new work. If it fails,
  Android ships with remote providers only until it is solved.
- A PDFium binding that exposes a box per character, which triage and
  born-digital extraction need and Android's built-in renderer lacks.
- Tesseract line boxes, the Anthropic Java SDK under R8, opening a desktop
  `.ocrproj` on device, and a foreground-service type that survives a long
  run and passes Play review.

## S-1: provider API key on desktop

**Control**: the key lives in the OS credential store through `keyring`.
With no store available it is held in memory for the session, with a
visible notice. It is never written to `settings.json`, the sidecar, a log,
a URL or an exception message, and the entry field masks it.

## S-2: provider API key on Android

**Control**: AES-GCM under a key held in the Android Keystore, ciphertext
in private preferences. A failed decrypt clears the entry.

## S-3: user-supplied provider URL

**Control**: `https` only. Plain `http` is accepted for a loopback address,
or for a private-range IP literal behind an explicit per-profile opt-in.
URLs carrying user info, a query or a fragment are rejected. A stored key
is bound to the origin it was entered for, so editing the host does not
reuse it.

## S-4: redirects carrying the key

**Control**: no API call follows a redirect. Python's standard opener
follows them and re-sends request headers, so the adapters install an
opener that refuses. The Anthropic base URL is not user-editable.

## S-5: pages leaving the machine

**Control**: consent is stored per project and confirmed per run, in a
dialog naming the provider, host, model and page count. The check is made
where engines are built, not only in the UI. Born-digital pages never
leave. Each page records the provider, host and model that produced it,
and the Extract tab shows whether the selected engine is local or remote.

## S-6: crafted files into native decoders

**Control**: caps on file size, page count and decoded pixels; image type
taken from magic bytes; decoding off the UI thread. On Android a picked
file is copied into private storage under a generated name before anything
parses it.

## S-7: model output into exports

**Found**: the DOCX table parser took `rowspan` and `colspan` from model
output with no bound and allocated a slot per spanned cell, and a control
character in stored text made the DOCX exporters raise and the FDX exporter
write a file that does not parse.

**Control**: spans are clamped to the table and a table asking for more
than 100 columns is exported as text. Characters XML cannot carry are
dropped when engine output is stored and again where exporters read page
text. Model output is only ever shown in a plain-text editor, never
rendered as HTML.

## S-8: provider responses

**Control**: every response is read through a byte cap and validated
against the expected shape before use. Every call has a timeout and checks
for cancellation.

## S-9: page text in logs

**Found**: `engines/vlm_engine.py` put up to 500 characters of an error
body, and the whole of an unexpected response, into exception text that is
logged and shown in the Extract tab.

**Control**: logs carry lengths, ids, status codes and hosts, never content.
A VLM error names the status and the server's error type, and an
unexpected response is described by its top-level keys.

## S-10: Android backups

**Control**: backup is disabled, and the data-extraction rules exclude
every domain from both cloud backup and device transfer.

## S-11: Android cleartext traffic

**Control**: cleartext is off by default. The local-network opt-in from S-3
is enforced on the resolved peer address by an interceptor, because the
platform's XML network policy cannot express private address ranges.

## S-12: Android exported components

**Control**: only the launcher activity and the share and open intent
filters are exported. The extraction service is not. Exports reach other
apps through a FileProvider with per-URI grants.
