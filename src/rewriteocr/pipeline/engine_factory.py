"""Builds the engines one extraction run uses, and owns their lifetime.

The pipeline works against an EngineSet and never constructs an engine, so a
test can hand it a fake and a new kind of engine is added here alone.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol

from rewriteocr.engines.base import LineOracle, OCREngine
from rewriteocr.engines.llama_server import LlamaServerManager
from rewriteocr.engines.remote.engine import RemoteEngine, RemoteSelection, build_transport
from rewriteocr.engines.tesseract_engine import TesseractEngine, find_tesseract
from rewriteocr.engines.vlm_engine import VLMEngine
from rewriteocr.modelmgr import store
from rewriteocr.modelmgr.manifest import ModelSpec, PreprocessSpec


@dataclass
class EngineSet:
    # Reads scanned pages. None: only born-digital pages can be extracted.
    primary: OCREngine | None
    # Present only beside a VLM primary; Tesseract alone has nothing to check against.
    crosscheck: LineOracle | None = None
    # None: render at the default DPI with no size limit.
    preprocess: PreprocessSpec | None = None
    # 'gpu' or 'cpu' for a local model; None when no model process runs.
    device: str | None = None
    # Restarts a crashed backend and returns the device it came back on.
    recover: Callable[[], str] | None = None


class StartupReporter(Protocol):
    def message(self, text: str) -> None: ...

    def device_changed(self, device: str) -> None: ...


@contextmanager
def build_engines(
    *,
    spec: ModelSpec | None,
    quant_name: str | None,
    mode: str,
    needs_model: bool,
    llama_server_path: str | None,
    tesseract_path: str | None,
    reporter: StartupReporter,
    remote: RemoteSelection | None = None,
    cancel: Callable[[], None] = lambda: None,
) -> Iterator[EngineSet]:
    """The engines for one run, stopped again on exit.

    `mode` is ExtractOptions.engine. The model server starts only when a
    scanned page needs it. With `remote`, scanned pages go to that provider
    and no local model starts; the caller has already checked consent."""
    tess_exe = find_tesseract(tesseract_path)
    tesseract = TesseractEngine(tess_exe) if tess_exe else None
    preprocess = spec.preprocess if spec else None

    if remote is not None and needs_model:
        host = remote.validated_url().host
        reporter.message(f"Sending scanned pages to {remote.provider.display_name} ({host}).")
        yield EngineSet(
            primary=RemoteEngine(remote.provider, host, build_transport(remote), cancel),
            crosscheck=tesseract,
            preprocess=remote.provider.preprocess,
        )
        return

    if not (needs_model and spec and mode != "tesseract"):
        yield EngineSet(primary=tesseract, preprocess=preprocess)
        return

    quant = spec.quant(quant_name or spec.quants[0].name)
    manager = LlamaServerManager(
        model_path=store.quant_path(spec, quant),
        mmproj_path=store.mmproj_path(spec),
        context_size=spec.context_size,
        exe_path=llama_server_path,
    )

    def restart_on_cpu() -> str:
        manager.start_cpu()
        return manager.device

    try:
        reporter.message(f"Starting {spec.display_name}...")
        manager.start()
        reporter.device_changed(manager.device)
        yield EngineSet(
            primary=VLMEngine(spec, manager),
            crosscheck=tesseract,
            preprocess=preprocess,
            device=manager.device,
            recover=restart_on_cpu,
        )
    finally:
        manager.stop()
