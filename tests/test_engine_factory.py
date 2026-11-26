"""build_engines: which engines a run gets, and that the executables the
user configured are the ones used."""

from __future__ import annotations

import pytest

from rewriteocr.modelmgr.manifest import default_model, load_manifest
from rewriteocr.pipeline import engine_factory
from rewriteocr.pipeline.engine_factory import build_engines
from rewriteocr.pipeline.extract import NullReporter


class _RecordingManager:
    """Stands in for LlamaServerManager without starting a process."""

    instances: list[_RecordingManager] = []

    def __init__(self, model_path, mmproj_path, context_size, exe_path=None) -> None:
        self.exe_path = exe_path
        self.device = "gpu"
        self.calls: list[str] = []
        _RecordingManager.instances.append(self)

    def start(self) -> None:
        self.calls.append("start")

    def start_cpu(self) -> None:
        self.calls.append("start_cpu")
        self.device = "cpu"

    def stop(self) -> None:
        self.calls.append("stop")


@pytest.fixture
def manager(monkeypatch):
    _RecordingManager.instances = []
    monkeypatch.setattr(engine_factory, "LlamaServerManager", _RecordingManager)
    return _RecordingManager


@pytest.fixture
def tesseract_exe(tmp_path):
    exe = tmp_path / "my-tesseract"
    exe.write_text("")
    return str(exe)


def _build(**overrides):
    kwargs = dict(
        spec=default_model(load_manifest()),
        quant_name=None,
        mode="auto",
        needs_model=True,
        llama_server_path=None,
        tesseract_path=None,
        reporter=NullReporter(),
    )
    kwargs.update(overrides)
    return build_engines(**kwargs)


def test_configured_executables_reach_the_engines(manager, tesseract_exe):
    with _build(llama_server_path="/opt/llama/llama-server", tesseract_path=tesseract_exe) as e:
        assert manager.instances[0].exe_path == "/opt/llama/llama-server"
        assert e.crosscheck.exe == tesseract_exe
        assert e.primary.engine_id.startswith("vlm:")
        assert e.device == "gpu"


def test_model_server_is_stopped_when_the_run_ends_or_fails(manager):
    with pytest.raises(RuntimeError):
        with _build():
            raise RuntimeError("run failed")
    assert manager.instances[0].calls == ["start", "stop"]


def test_recover_restarts_on_cpu_and_reports_the_device(manager):
    with _build() as engines:
        assert engines.recover() == "cpu"
    assert manager.instances[0].calls == ["start", "start_cpu", "stop"]


def test_tesseract_mode_starts_no_model_and_has_nothing_to_crosscheck(manager, tesseract_exe):
    with _build(mode="tesseract", tesseract_path=tesseract_exe) as engines:
        assert engines.primary.exe == tesseract_exe
        assert engines.crosscheck is None and engines.recover is None
    assert manager.instances == []


def test_born_digital_only_run_starts_no_model(manager):
    with _build(needs_model=False) as engines:
        assert engines.device is None
    assert manager.instances == []
