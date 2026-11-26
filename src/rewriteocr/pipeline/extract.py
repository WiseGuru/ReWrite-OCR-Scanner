"""Per-page extraction orchestration: dispatch by classification, apply
regions, run the parallel Tesseract cross-check, compute flags, and commit
each page in its own transaction.

Pure logic with callback reporting; the job layer wraps this in Qt signals.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from PIL import Image

from rewriteocr.core import figures as figures_mod
from rewriteocr.core.flags import (
    engine_disagreement_flag,
    low_yield_flag,
    repetition_flag,
    truncated_flag,
)
from rewriteocr.core.models import (
    FigureRef,
    Flag,
    PageHints,
    PageRecord,
    Region,
    RegionHints,
)
from rewriteocr.core.normalize import normalize_markdown
from rewriteocr.core.page_source import PageSource, open_source
from rewriteocr.core.pdf_io import PdfPageDamagedError
from rewriteocr.core.preprocess import estimate_skew, ink_ratio, prepare_model_image
from rewriteocr.core.rules import (
    filter_glyphs_excluding,
    glyphs_in_region,
    glyphs_to_text,
    regions_for_page,
)
from rewriteocr.core.sidecar import SidecarDB
from rewriteocr.core.triage import classify_page
from rewriteocr.engines.base import (
    EgressNotConsentedError,
    EngineCrashedError,
    EngineError,
    EngineFatalError,
    OCREngine,
)
from rewriteocr.engines.remote.engine import RemoteSelection
from rewriteocr.jobs.control import JobControl
from rewriteocr.modelmgr.manifest import ModelSpec
from rewriteocr.pipeline.engine_factory import EngineSet, build_engines

log = logging.getLogger("rewriteocr.pipeline")

TEXT_LAYER_ENGINE_ID = "text_layer"
MAX_CRASH_RESTARTS = 2
DEFAULT_RENDER_DPI = 200


class Reporter(Protocol):
    def progress(self, done: int, total: int, eta_s: float | None) -> None: ...

    def page_done(self, page_index: int) -> None: ...

    def device_changed(self, device: str) -> None: ...

    def message(self, text: str) -> None: ...


class NullReporter:
    def progress(self, done: int, total: int, eta_s: float | None) -> None: ...

    def page_done(self, page_index: int) -> None: ...

    def device_changed(self, device: str) -> None: ...

    def message(self, text: str) -> None: ...


@dataclass
class ExtractOptions:
    spec: ModelSpec | None = None  # None: no VLM available (text layer + Tesseract only)
    quant_name: str | None = None
    engine: str = "auto"  # 'auto' | 'tesseract'
    page_indices: list[int] | None = None  # None: every page without extracted_text
    clear_edited: bool = False
    repeat_penalty_override: float | None = None
    figures_dir: Path | None = None
    # Executables the user pointed the app at; None searches PATH.
    llama_server_path: str | None = None
    tesseract_path: str | None = None
    # Set: scanned pages are sent to this provider instead of a local model.
    remote: RemoteSelection | None = None


@dataclass
class ExtractStats:
    pages_done: int = 0
    pages_failed: list[int] = field(default_factory=list)
    device_fallback: bool = False
    engine_switches: list[int] = field(default_factory=list)


def run_triage(
    source_path: Path,
    sidecar: SidecarDB,
    control: JobControl,
    reporter: Reporter,
    password: str | None = None,
) -> list[PageRecord]:
    """Classify every page and populate the pages table. `source_path` is a
    PDF, or an image project's page folder."""
    with open_source(source_path, password=password) as doc:
        records: list[PageRecord] = []
        for i in range(doc.page_count):
            control.checkpoint()
            w, h = doc.page_size_pt(i)
            try:
                result = classify_page(doc, i)
                classification = result.classification
            except PdfPageDamagedError:
                classification = "scanned"
            records.append(
                PageRecord(
                    page_index=i,
                    classification=classification,
                    width_pt=w,
                    height_pt=h,
                )
            )
            reporter.progress(i + 1, doc.page_count, None)
        sidecar.insert_pages(records)
        return records


@dataclass
class _PageRead:
    markdown: str = ""
    engines_used: list[str] = field(default_factory=list)
    # The model behind the first model-backed result, for page provenance.
    model_id: str | None = None
    model_revision: str | None = None
    cross_text: str | None = None
    truncated: bool = False

    def note(self, result) -> None:
        self.truncated = self.truncated or result.truncated
        if result.engine_id not in self.engines_used:
            self.engines_used.append(result.engine_id)
        if self.model_id is None and result.model_id is not None:
            self.model_id, self.model_revision = result.model_id, result.model_revision

    @property
    def engine_used(self) -> str:
        return "+".join(self.engines_used)


def _region_sort_key(r: Region):
    return (r.order_index, r.id or 0)


def _mask_regions(image: Image.Image, regions: list[Region]) -> Image.Image:
    """Paint excluded areas white so the VLM never sees them."""
    if not regions:
        return image
    out = image.copy()
    for r in regions:
        rn = r.normalized()
        box = (
            round(rn.x0 * out.width),
            round(rn.y0 * out.height),
            round(rn.x1 * out.width),
            round(rn.y1 * out.height),
        )
        out.paste("white", box)
    return out


class _PageExtractor:
    def __init__(
        self,
        doc: PageSource,
        sidecar: SidecarDB,
        regions: list[Region],
        engines: EngineSet,
        opts: ExtractOptions,
        control: JobControl,
        reporter: Reporter,
        stats: ExtractStats,
    ) -> None:
        self.doc = doc
        self.sidecar = sidecar
        self.regions = regions
        self.engines = engines
        self.opts = opts
        self.control = control
        self.reporter = reporter
        self.stats = stats
        self.render_dpi = (
            engines.preprocess.dpi if engines.preprocess else DEFAULT_RENDER_DPI
        )
        self._cross_pool = ThreadPoolExecutor(max_workers=1) if engines.crosscheck else None

    def close(self) -> None:
        if self._cross_pool:
            self._cross_pool.shutdown(wait=False, cancel_futures=True)

    # -- helpers -------------------------------------------------------------

    def _render_for_model(self, page: PageRecord) -> tuple[Image.Image, float]:
        rendered = self.doc.render_page(page.page_index, self.render_dpi, page.rotation)
        angle = page.deskew_angle
        if page.classification != "born_digital" and angle == 0.0:
            angle = estimate_skew(rendered)
            if angle:
                self.sidecar.set_deskew_angle(page.page_index, angle)
        if self.engines.preprocess:
            image = prepare_model_image(rendered, angle, self.engines.preprocess)
        else:
            image = prepare_model_image_no_spec(rendered, angle)
        return image, angle

    def _figures_dir(self) -> Path:
        if self.opts.figures_dir:
            return self.opts.figures_dir
        return self.sidecar.path.parent / (self.sidecar.path.stem + "_figures")

    def _choose_region_engine(
        self, image: Image.Image, region: Region, page_index: int, primary: OCREngine
    ) -> OCREngine:
        """VLMs loop on very short fragments; below min_region_lines the
        region routes to the cross-check engine. Never silent: recorded in
        stats and reported."""
        oracle = self.engines.crosscheck
        if oracle is None:
            return primary
        min_lines = primary.capabilities().min_region_lines
        if min_lines <= 0 or region.kind in ("table", "figure"):
            return primary
        rn = region.normalized()
        try:
            n_lines = oracle.count_lines_in_region(image, rn.x0, rn.y0, rn.x1, rn.y1)
        except EngineError:
            return primary
        if n_lines < min_lines:
            if page_index not in self.stats.engine_switches:
                self.stats.engine_switches.append(page_index)
            self.reporter.message(
                f"Page {page_index + 1}: a small region was read with Tesseract"
                f" because it has fewer than {min_lines} text lines."
            )
            return oracle
        return primary

    # -- born-digital path ---------------------------------------------------

    def extract_born_digital(self, page: PageRecord) -> str:
        idx = page.page_index
        page_regions = regions_for_page(self.regions, idx)
        glyphs = self.doc.page_glyphs(idx)

        if not page_regions:
            text = self.doc.page_text(idx).replace("\r\n", "\n").replace("\r", "\n")
            return normalize_markdown(text)

        kept = filter_glyphs_excluding(glyphs, page_regions)
        ordered = [r for r in page_regions if r.kind in ("column", "heading", "table", "figure")]
        parts: list[str] = []
        consumed_regions = []
        figure_seq = 0
        rendered: Image.Image | None = None
        for region in sorted(ordered, key=_region_sort_key):
            if region.kind == "figure":
                if rendered is None:
                    rendered = self.doc.render_page(idx, self.render_dpi, page.rotation)
                figure_seq += 1
                rel = figures_mod.save_figure(
                    rendered, region, self._figures_dir(), idx, figure_seq
                )
                self.sidecar.add_figure(
                    FigureRef(page_index=idx, file_path=rel, region_id=region.id)
                )
                parts.append(f"![Figure]({rel})")
                consumed_regions.append(region)
                continue
            selected = glyphs_in_region(kept, region)
            text = glyphs_to_text(selected)
            if not text:
                consumed_regions.append(region)
                continue
            if region.kind == "heading":
                level = region.heading_level or 1
                text = "#" * level + " " + " ".join(text.split())
            parts.append(text)
            consumed_regions.append(region)

        if ordered:
            # Explicit regions define the content; anything outside a drawn
            # column/heading/table/figure region but inside no exclude region
            # is appended afterward so nothing is silently lost.
            leftover = kept
            for region in consumed_regions:
                selected = set(id(g) for g in glyphs_in_region(kept, region))
                leftover = [g for g in leftover if id(g) not in selected]
            tail = glyphs_to_text(leftover)
            if tail:
                parts.append(tail)
            return normalize_markdown("\n\n".join(p for p in parts if p))

        # Exclusions only: rebuild text from the filtered glyph set.
        return normalize_markdown(glyphs_to_text(kept))

    # -- scanned path --------------------------------------------------------

    def extract_scanned(self, page: PageRecord) -> _PageRead:
        idx = page.page_index
        image, _ = self._render_for_model(page)
        page_regions = regions_for_page(self.regions, idx)
        excludes = [r for r in page_regions if r.kind == "exclude"]
        structural = sorted(
            [r for r in page_regions if r.kind in ("column", "heading", "table", "figure")],
            key=_region_sort_key,
        )
        # Column and heading regions mean the user has drawn the reading
        # order explicitly: only regions are transcribed, in order. Table and
        # figure regions alone are carve-outs: the rest of the page is still
        # read normally, with the carved areas masked so they are not
        # transcribed twice.
        explicit_layout = any(r.kind in ("column", "heading") for r in structural)
        masked = _mask_regions(image, excludes)

        primary = self.engines.primary
        if primary is None:
            raise EngineError(
                "No OCR engine is available for scanned pages. Download a model"
                " or install Tesseract."
            )

        cross_future: Future | None = None
        if self._cross_pool is not None:
            oracle = self.engines.crosscheck
            cross_future = self._cross_pool.submit(
                lambda: oracle.extract_page(masked, PageHints(page_index=idx)).markdown
            )

        read = _PageRead()
        if structural and not explicit_layout:
            # Page-level read with table and figure areas masked out, then
            # the carve-outs appended in their explicit order.
            page_masked = _mask_regions(masked, structural)
            hints = PageHints(
                page_index=idx, repeat_penalty_override=self.opts.repeat_penalty_override
            )
            result = self._run_with_crash_fallback(
                lambda: primary.extract_page(page_masked, hints)
            )
            parts = [normalize_markdown(result.markdown)]
            read.note(result)
            figure_seq = 0
            for region in structural:
                self.control.checkpoint()
                if region.kind == "figure":
                    figure_seq += 1
                    rel = figures_mod.save_figure(
                        image, region, self._figures_dir(), idx, figure_seq
                    )
                    self.sidecar.add_figure(
                        FigureRef(page_index=idx, file_path=rel, region_id=region.id)
                    )
                    parts.append(f"![Figure]({rel})")
                    continue
                crop = figures_mod.crop_region(masked, region)
                engine = self._choose_region_engine(masked, region, idx, primary)
                region_hints = RegionHints(page_index=idx, kind="table")
                r = self._run_with_crash_fallback(
                    lambda e=engine, c=crop, h=region_hints: e.extract_region(c, h)
                )
                text = normalize_markdown(r.markdown)
                if text:
                    parts.append(text)
                read.note(r)
            read.markdown = "\n\n".join(p for p in parts if p)
        elif structural:
            parts: list[str] = []
            figure_seq = 0
            for region in structural:
                self.control.checkpoint()
                if region.kind == "figure":
                    figure_seq += 1
                    rel = figures_mod.save_figure(
                        image, region, self._figures_dir(), idx, figure_seq
                    )
                    self.sidecar.add_figure(
                        FigureRef(page_index=idx, file_path=rel, region_id=region.id)
                    )
                    parts.append(f"![Figure]({rel})")
                    continue
                crop = figures_mod.crop_region(masked, region)
                engine = self._choose_region_engine(masked, region, idx, primary)
                hints = RegionHints(
                    page_index=idx,
                    kind=region.kind if region.kind == "table" else "column",
                    heading_level=region.heading_level,
                )
                result = self._run_with_crash_fallback(
                    lambda e=engine, c=crop, h=hints: e.extract_region(c, h)
                )
                text = normalize_markdown(result.markdown)
                if region.kind == "heading" and text:
                    level = region.heading_level or 1
                    text = "#" * level + " " + " ".join(text.split())
                if text:
                    parts.append(text)
                read.note(result)
            read.markdown = "\n\n".join(parts)
        else:
            hints = PageHints(
                page_index=idx, repeat_penalty_override=self.opts.repeat_penalty_override
            )
            result = self._run_with_crash_fallback(
                lambda: primary.extract_page(masked, hints)
            )
            read.markdown = normalize_markdown(result.markdown)
            read.note(result)

        if cross_future is not None:
            try:
                read.cross_text = cross_future.result(timeout=300)
            except Exception as exc:  # cross-check is advisory, never fatal
                log.warning("Tesseract cross-check failed on page %d: %s", idx, exc)
        return read

    def _run_with_crash_fallback(self, call):
        """On a dead backend (OOM or crash), recover and retry, up to the
        restart cap. The run is flagged via stats.device_fallback."""
        attempts = 0
        while True:
            try:
                return call()
            except EngineCrashedError as exc:
                attempts += 1
                recover = self.engines.recover
                if recover is None or attempts > MAX_CRASH_RESTARTS:
                    raise
                log.warning("Engine crashed (%s); restarting on CPU", exc)
                self.reporter.message(
                    "The model backend stopped responding; continuing on CPU."
                )
                device = recover()
                self.stats.device_fallback = True
                self.reporter.device_changed(device)

    # -- flags ---------------------------------------------------------------

    def compute_flags(
        self, page: PageRecord, markdown: str, cross_text: str | None
    ) -> list[Flag]:
        flags: list[Flag] = []
        idx = page.page_index
        rep = repetition_flag(idx, markdown)
        if rep:
            flags.append(rep)
        if page.classification != "born_digital":
            try:
                rendered = self.doc.render_page(idx, self.render_dpi, page.rotation)
                ratio = ink_ratio(rendered)
                ly = low_yield_flag(idx, markdown, ratio, rendered.width * rendered.height)
                if ly:
                    flags.append(ly)
            except PdfPageDamagedError:
                pass
        if cross_text:
            dis = engine_disagreement_flag(idx, markdown, cross_text)
            if dis:
                flags.append(dis)
        return flags


def prepare_model_image_no_spec(rendered: Image.Image, deskew_angle: float) -> Image.Image:
    from rewriteocr.core.preprocess import apply_deskew

    return apply_deskew(rendered, deskew_angle)


def _require_egress_consent(sidecar: SidecarDB, remote: RemoteSelection) -> None:
    """Refuse to send a page anywhere the user has not agreed to for this
    project. The UI asks first; this is the check that cannot be skipped."""
    host = remote.validated_url().host
    if not sidecar.has_egress_consent(remote.provider.id, host, remote.model):
        raise EgressNotConsentedError(
            f"This project has no recorded consent to send pages to"
            f" {remote.provider.display_name} at {host} ({remote.model})."
        )


def extract_document(
    source_path: Path,
    sidecar: SidecarDB,
    opts: ExtractOptions,
    control: JobControl,
    reporter: Reporter,
    password: str | None = None,
    engines: EngineSet | None = None,
) -> ExtractStats:
    """Extract the selected pages, committing each page atomically.

    `engines` is for callers that own their engines' lifetime (tests);
    left out, the run builds its own from `opts` and stops them at the end."""
    stats = ExtractStats()
    pages = sidecar.get_pages()
    if opts.page_indices is not None:
        wanted = set(opts.page_indices)
        targets = [p for p in pages if p.page_index in wanted]
    else:
        targets = [p for p in pages if p.extracted_text is None]
    if not targets:
        reporter.message("Nothing to extract.")
        return stats

    regions = sidecar.list_regions()
    needs_model = any(p.classification != "born_digital" for p in targets)
    if engines is None and opts.remote is not None and needs_model:
        _require_egress_consent(sidecar, opts.remote)
    with ExitStack() as stack:
        if engines is None:
            engines = stack.enter_context(
                build_engines(
                    spec=opts.spec,
                    quant_name=opts.quant_name,
                    mode=opts.engine,
                    needs_model=needs_model,
                    llama_server_path=opts.llama_server_path,
                    tesseract_path=opts.tesseract_path,
                    reporter=reporter,
                    remote=opts.remote,
                    cancel=control.checkpoint,
                )
            )
        if engines.device == "cpu":
            stats.device_fallback = True
        doc = stack.enter_context(open_source(source_path, password=password))
        extractor = _PageExtractor(
            doc, sidecar, regions, engines, opts, control, reporter, stats
        )
        stack.callback(extractor.close)
        durations: dict[str, list[float]] = {"born": [], "scanned": []}
        for n, page in enumerate(targets):
            control.checkpoint()
            started = time.monotonic()
            try:
                if page.classification == "born_digital":
                    read = _PageRead(
                        markdown=extractor.extract_born_digital(page),
                        engines_used=[TEXT_LAYER_ENGINE_ID],
                    )
                else:
                    read = extractor.extract_scanned(page)
                flags = extractor.compute_flags(page, read.markdown, read.cross_text)
                if read.truncated:
                    flags.append(truncated_flag(page.page_index))
                sidecar.write_page_result(
                    page.page_index, read.markdown, read.engine_used,
                    read.model_id, read.model_revision,
                    flags, clear_edited=opts.clear_edited,
                )
                stats.pages_done += 1
            except EngineFatalError:
                raise
            except (PdfPageDamagedError, EngineError) as exc:
                log.error("Page %d failed: %s", page.page_index, exc)
                stats.pages_failed.append(page.page_index)
                reporter.message(f"Page {page.page_index + 1} failed: {exc}")
            finally:
                kind = "born" if page.classification == "born_digital" else "scanned"
                durations[kind].append(time.monotonic() - started)
            reporter.page_done(page.page_index)
            eta = _estimate_eta(targets[n + 1 :], durations)
            reporter.progress(n + 1, len(targets), eta)
    return stats


def _estimate_eta(
    remaining: list[PageRecord], durations: dict[str, list[float]]
) -> float | None:
    def avg(kind: str, fallback: float) -> float:
        vals = durations[kind]
        return sum(vals) / len(vals) if vals else fallback

    if not remaining:
        return 0.0
    if not durations["born"] and not durations["scanned"]:
        return None
    born_avg = avg("born", 0.2)
    scanned_avg = avg("scanned", 10.0)
    return sum(
        born_avg if p.classification == "born_digital" else scanned_avg for p in remaining
    )
