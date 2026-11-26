# Security: trust boundaries and controls

Update this doc in the same change as any behavior it describes. Findings
and their dispositions are in [../ROADMAP.md](../ROADMAP.md) (S-n rows);
this file is the as-built description of the controls.

The app's default is that nothing leaves the machine. The one exception is
a remote OCR provider the user configured and confirmed, and everything
below about keys, URLs and egress exists to keep that exception narrow.

## What is untrusted

| Input | Where it enters |
|---|---|
| A PDF or image the user picked | `core/pdf_io.py`, `core/page_source.py` |
| Text an OCR engine returned, local or remote | every `OCREngine` result |
| A provider's HTTP response | `engines/remote/http.py`, the Anthropic SDK |
| A base URL, model name, project name the user typed | the provider dialog, the import dialog |

Engine output is treated as untrusted whichever engine produced it. Page
content is also untrusted input *to* a remote model; no tool is ever
attached to a request, so the worst a crafted page can do is produce wrong
text.

## Controls, by flow

Each line below is computed by the `secure-code` skill's `flag.mjs`; do not
edit an id by hand.

**API key storage** (S-1, `engines/remote/secrets.py`)
`[untrusted: user-input -> store; guard: sandbox:KeyringSecretStore] A06:2025 CWE-312`

- A key lives in the OS credential store through `keyring`
  (`KeyringSecretStore`). With no usable backend, `open_secret_store`
  returns `MemorySecretStore`: the key lasts for the session and the
  provider dialog says so. There is no file fallback.
- The credential account is `<provider-id>@<origin>` (`key_account`).
  Saving a profile with a different origin deletes the old key instead of
  reusing it, so a key entered for one host is never sent to another.
- A key is never written to `settings.json`, the sidecar, a log or a URL.
  `RemoteSelection.api_key` is excluded from `repr`, and the dialog masks
  the field.

**User-supplied base URL** (S-3, `engines/remote/urlpolicy.py`)
`[untrusted: user-input -> fetch; guard: allowlist:validate_base_url] A01:2025 API7:2023 CWE-918`

- `https` is always accepted. Plain `http` is accepted for `localhost` or a
  loopback IP literal, and for a private-range IP literal only when the
  profile's local-network option is on. A host name over `http` is refused
  because it could resolve anywhere.
- A URL with user info, a query or a fragment is refused. A URL is
  validated, never repaired.
- Only the OpenAI-compatible provider has an editable URL. The others use
  the manifest's fixed URL whatever is typed.

**Redirects** (S-4, `engines/remote/http.py`)

- `post_json` uses an opener that refuses every redirect, because
  `urllib` would re-send the `Authorization` header to the new location. A
  3xx surfaces as `RemoteResponseError`.

**Pages leaving the machine** (S-5)
`[untrusted: retrieved-doc -> egress; guard: confirm:_require_egress_consent] A01:2025 CWE-201`

- `confirm_egress` (`ui/dialogs/remote_dialog.py`) asks before every run
  that would send a page, naming the provider, host, model and page count,
  and records the answer in the project's `egress_consent` table.
- `extract_document` calls `_require_egress_consent` before any engine is
  built and raises `EgressNotConsentedError` when the sidecar has no row
  for that exact provider, host and model. The UI prompt is a courtesy;
  this check is the control.
- Born-digital pages are converted from their text layer and are never
  sent. A run with no scanned page needs no consent and makes no request.
- The Tesseract cross-check stays local when the primary engine is remote.
- Each page records `engine_used` as `remote:<provider>@<host>` and
  `model_id` as the model the provider reports having served.
- The Extract tab shows "Local" or "Remote" for the selected engine at all
  times.

**Provider responses** (S-8, `engines/remote/http.py`)
`[untrusted: network -> deserialize; guard: schema:post_json] A08:2025 API10:2023 CWE-502`
`[untrusted: network -> resource; guard: cap:post_json] A10:2025 API4:2023 CWE-770`

- A response is read in chunks through the provider's `max_response_bytes`
  cap, parsed as JSON, and each transport checks the fields it needs
  before using them. Anything else is `RemoteResponseError`.
- Every call has the provider's timeout. Cancellation is checked between
  response chunks, between Anthropic stream events, and every half second
  of a retry wait.
- Retries are bounded by the provider's `max_retries`, and a requested wait
  longer than `MAX_RETRY_WAIT_S` fails the page instead of stalling the run.
- A rejected key raises `RemoteAuthError`, which ends the run after one
  request instead of failing every page at one paid request each.

**Files into native decoders** (S-6)
`[untrusted: file -> native; guard: allowlist:open_image] CWE-787`
`[untrusted: file -> resource; guard: cap:inspect_images] A10:2025 CWE-770`
`[untrusted: file -> path; guard: allowlist:project_slug] A01:2025 CWE-22`

- Image limits and the decoder allowlist are described in
  [DATA-MODEL.md](DATA-MODEL.md). A PDF is opened with no size, page or
  pixel cap; that part of S-6 is open.

**Engine output into exports and logs** (S-7, S-9)
`[untrusted: model-output -> resource; guard: cap:MAX_TABLE_COLS] A10:2025 LLM06:2026 ASI08 CWE-770`
`[untrusted: model-output -> log; guard: schema:error_type] A09:2025 LLM10:2026 CWE-532`

- Table spans are clamped and XML-invalid characters are stripped; see
  [PIPELINE.md](PIPELINE.md).
- Engine output is shown only in a plain-text editor.
- An engine error carries a status code and the provider's `error.type`
  (`engines/base.error_type`), never the body. SDK error messages are
  dropped for the same reason. Logs hold lengths, ids, statuses and hosts.

## What is sent to a provider

One PNG of the page (or of a drawn region) per request, and a fixed prompt
from the manifest. No file name, project name, page number, or text from
any other page.
