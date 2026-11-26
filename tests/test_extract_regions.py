"""The scanned-page path of the extractor, driven by fake engines: region
modes, masking, small-region routing, crash recovery and provenance."""

from __future__ import annotations

import pytest
from conftest import PAGE_TEXT, FakeEngine

from rewriteocr.core.models import PageResult, Region
from rewriteocr.core.pdf_io import sha256_of_file
from rewriteocr.core.sidecar import SidecarDB
from rewriteocr.engines.base import EngineCrashedError, EngineFatalError
from rewriteocr.jobs.control import JobControl
from rewriteocr.pipeline.engine_factory import EngineSet
from rewriteocr.pipeline.extract import (
    MAX_CRASH_RESTARTS,
    ExtractOptions,
    NullReporter,
    extract_document,
    run_triage,
)


@pytest.fixture
def sidecar(scanned_pdf, tmp_path):
    db = SidecarDB(tmp_path / "scan.ocrproj")
    db.initialize(sha256_of_file(scanned_pdf), "scan.pdf", 3)
    run_triage(scanned_pdf, db, JobControl(), NullReporter())
    yield db
    db.close()


def _extract(scanned_pdf, sidecar, engines, pages=(0,)):
    opts = ExtractOptions(page_indices=list(pages))
    return extract_document(
        scanned_pdf, sidecar, opts, JobControl(), NullReporter(), engines=engines
    )


def _region(kind, order, box, heading_level=None) -> Region:
    x0, y0, x1, y1 = box
    return Region("all", kind, order, x0, y0, x1, y1, heading_level=heading_level)


def _is_blank(image, box) -> bool:
    x0, y0, x1, y1 = box
    crop = image.convert("L").crop(
        (round(x0 * image.width), round(y0 * image.height),
         round(x1 * image.width), round(y1 * image.height))
    )
    return crop.getextrema() == (255, 255)


# The fixture page has three text lines in its top fifth and nothing below.
TEXT_BAND = (0.0, 0.0, 1.0, 0.2)


def test_page_without_regions_is_read_whole_and_records_the_model(scanned_pdf, sidecar):
    primary = FakeEngine(model=("glm-ocr", "rev1"))
    stats = _extract(scanned_pdf, sidecar, EngineSet(primary=primary))
    page = sidecar.get_page(0)
    assert stats.pages_done == 1 and stats.pages_failed == []
    assert page.extracted_text == PAGE_TEXT
    assert (page.engine_used, page.model_id, page.model_revision) == (
        "fake", "glm-ocr", "rev1"
    )
    assert not _is_blank(primary.page_images[0], TEXT_BAND)


def test_exclude_region_is_masked_for_primary_and_crosscheck(scanned_pdf, sidecar):
    sidecar.add_region(_region("exclude", 0, TEXT_BAND))
    primary, oracle = FakeEngine(), FakeEngine("oracle")
    _extract(scanned_pdf, sidecar, EngineSet(primary=primary, crosscheck=oracle))
    assert _is_blank(primary.page_images[0], TEXT_BAND)
    assert _is_blank(oracle.page_images[0], TEXT_BAND)


def test_crosscheck_that_disagrees_flags_the_page(scanned_pdf, sidecar):
    primary, oracle = FakeEngine(), FakeEngine("oracle")
    oracle.extract_page = lambda image, hints: PageResult(
        "Completely unrelated words about harbours, tides and winter shipping lanes.",
        "oracle",
    )
    _extract(scanned_pdf, sidecar, EngineSet(primary=primary, crosscheck=oracle))
    assert "engine_disagreement" in {f.kind for f in sidecar.flags_for_page(0)}
    assert sidecar.get_page(0).engine_used == "fake"


def test_column_and_heading_regions_are_the_only_text_in_drawn_order(scanned_pdf, sidecar):
    sidecar.add_region(_region("column", 2, (0.0, 0.5, 1.0, 1.0)))
    sidecar.add_region(_region("heading", 1, TEXT_BAND, heading_level=2))
    primary = FakeEngine()
    _extract(scanned_pdf, sidecar, EngineSet(primary=primary))
    assert primary.page_images == []
    assert sidecar.get_page(0).extracted_text == "## fake region 1\n\nfake region 2"


def test_table_region_alone_is_carved_out_of_a_whole_page_read(scanned_pdf, sidecar):
    sidecar.add_region(_region("table", 0, TEXT_BAND))
    primary = FakeEngine()
    _extract(scanned_pdf, sidecar, EngineSet(primary=primary))
    assert _is_blank(primary.page_images[0], TEXT_BAND)
    kind, crop = primary.region_calls[0]
    assert kind == "table"
    assert not _is_blank(crop, (0.0, 0.0, 1.0, 1.0))
    assert sidecar.get_page(0).extracted_text == f"{PAGE_TEXT}\n\nfake region 1"


def test_region_with_too_few_lines_is_read_by_the_crosscheck_engine(scanned_pdf, sidecar):
    sidecar.add_region(_region("column", 0, TEXT_BAND))
    primary = FakeEngine(min_region_lines=2, model=("glm-ocr", "rev1"))
    oracle = FakeEngine("oracle")
    oracle.lines_in_any_region = 1
    stats = _extract(scanned_pdf, sidecar, EngineSet(primary=primary, crosscheck=oracle))
    page = sidecar.get_page(0)
    assert primary.region_calls == []
    assert page.extracted_text == "oracle region 1"
    assert (page.engine_used, page.model_id) == ("oracle", None)
    assert stats.engine_switches == [0]


def test_crash_is_recovered_and_the_page_retried(scanned_pdf, sidecar):
    primary = FakeEngine()
    primary.failures = [EngineCrashedError("gone")]
    recoveries = []
    engines = EngineSet(primary=primary, recover=lambda: recoveries.append(1) or "cpu")
    stats = _extract(scanned_pdf, sidecar, engines)
    assert recoveries == [1]
    assert stats.pages_done == 1 and stats.device_fallback
    assert sidecar.get_page(0).extracted_text == PAGE_TEXT


def test_repeated_crashes_stop_at_the_restart_cap_and_fail_the_page(scanned_pdf, sidecar):
    primary = FakeEngine()
    primary.failures = [EngineCrashedError("gone")] * (MAX_CRASH_RESTARTS + 5)
    recoveries = []
    engines = EngineSet(primary=primary, recover=lambda: recoveries.append(1) or "cpu")
    stats = _extract(scanned_pdf, sidecar, engines)
    assert len(recoveries) == MAX_CRASH_RESTARTS
    assert stats.pages_failed == [0]
    assert sidecar.get_page(0).extracted_text is None


def test_crash_without_a_recovery_fails_the_page_once(scanned_pdf, sidecar):
    primary = FakeEngine()
    primary.failures = [EngineCrashedError("gone")]
    stats = _extract(scanned_pdf, sidecar, EngineSet(primary=primary))
    assert stats.pages_failed == [0]
    assert primary.page_images == []


def test_fatal_error_stops_the_run_and_keeps_earlier_pages(scanned_pdf, sidecar):
    primary = FakeEngine()
    _extract(scanned_pdf, sidecar, EngineSet(primary=primary), pages=(0,))
    primary.failures = [EngineFatalError("key rejected")]
    with pytest.raises(EngineFatalError):
        _extract(scanned_pdf, sidecar, EngineSet(primary=primary), pages=(1, 2))
    assert len(primary.page_images) == 1
    assert sidecar.get_page(0).extracted_text == PAGE_TEXT
    assert sidecar.get_page(1).extracted_text is None


def test_no_engine_fails_scanned_pages_with_a_reason(scanned_pdf, sidecar):
    messages = []

    class Reporter(NullReporter):
        def message(self, text: str) -> None:
            messages.append(text)

    stats = extract_document(
        scanned_pdf, sidecar, ExtractOptions(page_indices=[0]), JobControl(), Reporter(),
        engines=EngineSet(primary=None),
    )
    assert stats.pages_failed == [0]
    assert "No OCR engine is available" in messages[0]
