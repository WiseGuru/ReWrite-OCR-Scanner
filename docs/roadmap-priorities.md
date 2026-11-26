# Roadmap priorities: the cross-item working queue

> **This is the priority queue, not the record.** [../ROADMAP.md](../ROADMAP.md)
> owns what was requested and what happened to it, and [closed/](closed/)
> owns the evidence behind anything settled. This file only orders the
> **open** work by impact and names the next concrete action each item
> needs. **Update it in the same change as the work it schedules; delete a
> row when its item closes.** A struck-through row is a row that should
> have been deleted.
>
> Ordering agreed with the owner **2026-11-26**; last reconciled
> **2026-11-26**.
>
> Reading this file top to bottom should be reading every open thread in
> the project. The detail does not move here: each row points at its owner.

## P0: drop everything

Empty is the healthy state. An occupant here is blocking or urgent.

| # | Item | What it needs |
|---|---|---|

## P1: highest impact-per-effort

| # | Item | What it needs |
|---|---|---|
| (release) | Stable 0.1.0 | A fresh prerelease tag, the manual test pass in [../RELEASING.md](../RELEASING.md), version bump, bare tag |
| FR-3 | Screenplay exporters | Open a generated .fdx in real Final Draft and the .docx in Word, confirming the element types, the all-caps style property and the Courier substitution. Unit tests cannot cover either |
| S-7, S-9 | Table span caps, control-character stripping, no page text in logs | Controls are built and tested in the working tree; commit them, then close both rows in a docs-only change |
| FR-7 (prerequisites) | Engine injection, settings paths, fake-engine coverage | Built and tested in the working tree (`pipeline/engine_factory.py`, `tests/test_extract_regions.py`); commit |
| FR-6, S-6 | Photo import, decoder caps | Desktop import is built and tested in the working tree; commit, then import a real set of phone photos end to end. S-6 still needs size, page and pixel caps on PDF open |
| FR-7, S-1, S-3, S-4, S-5, S-8 | Remote providers with their controls | Built and tested in the working tree against stubs. Commit, then run one scanned page through each real service with a real key, and check a saved key survives a restart of the packaged app |

## P2: scheduled behind P1

| # | Item | What it needs |
|---|---|---|
| FR-8 | Shared conformance suite | Add `conformance/` and `scripts/gen_conformance.py`; convert normalize, flags and stitching first |
| FR-9, S-2, S-10, S-11, S-12 | Android app and its controls | Feasibility spike on a real phone, starting with llama.cpp vision; no app code before its verdicts are written down |
| FR-2 | Lower Linux glibc floor | Owner decision: which distros must run the AppImage; then pin the release runner |
| FR-1 | Flatpak, then .deb/.rpm | Deliberately parked until near the full release |
| FR-4 | Per-line geometry on scanned pages | Owner decision on whether scanned-script accuracy justifies a schema bump and an `OCREngine` contract change; evidence is a born-digital versus scanned comparison of the same script |

## P3: closeout and verification debt

| # | Item | Notes |
|---|---|---|
| (chore) | Bump GitHub Actions to Node-24 majors | Deprecation warnings only today; owner: [../.github/workflows/release.yml](../.github/workflows/release.yml) and ci.yml |
