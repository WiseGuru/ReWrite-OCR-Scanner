"""Engine interface. UI features gate on capabilities(); nothing degrades silently."""

from __future__ import annotations

import json
from typing import Protocol, runtime_checkable

from PIL import Image

from rewriteocr.core.models import (
    Capabilities,
    PageHints,
    PageResult,
    RegionHints,
    RegionResult,
)


class EngineError(Exception):
    """Base for engine failures that the pipeline can catch and route around."""


class EngineUnavailableError(EngineError):
    """The engine's backing binary or server is not present or not healthy."""


class EngineCrashedError(EngineError):
    """The backing process died mid-request. May trigger CPU fallback."""


class EngineFatalError(EngineError):
    """No later page can succeed either, so the run stops instead of failing
    page by page."""


class RemoteAuthError(EngineFatalError):
    """The provider rejected the API key, or the key may not use the model."""


class EgressNotConsentedError(EngineFatalError):
    """A remote provider was selected without recorded consent for this
    project to send pages to it."""


class RemoteEngineError(EngineError):
    """A remote provider failed one page. Never an EngineCrashedError: there
    is no local process to restart."""


class RemoteRateLimitError(RemoteEngineError):
    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class RemoteServerError(RemoteEngineError):
    """A 5xx from the provider; worth retrying."""


class RemoteNetworkError(RemoteEngineError):
    """No response: connection failure or timeout; worth retrying."""


class RemoteBadRequestError(RemoteEngineError):
    """The provider refused this request as malformed, too large, or naming
    an unknown model."""


class RemoteRefusalError(RemoteEngineError):
    """The model declined to transcribe the page."""


class RemoteResponseError(RemoteEngineError):
    """The response was oversize or not the shape the provider documents."""


def error_type(raw: bytes) -> str:
    """The `error.type` of an error body. Errors and logs carry this and never
    the body's free text, which can quote the page (S-9)."""
    try:
        return str(json.loads(raw)["error"]["type"])[:64]
    except (ValueError, KeyError, TypeError):
        return "unrecognized error body"


@runtime_checkable
class OCREngine(Protocol):
    def capabilities(self) -> Capabilities: ...

    def extract_page(self, image: Image.Image, hints: PageHints) -> PageResult: ...

    def extract_region(self, image: Image.Image, hints: RegionHints) -> RegionResult: ...


@runtime_checkable
class LineOracle(OCREngine, Protocol):
    """A second engine that can also count text lines. It cross-checks the
    primary engine's page and reads the regions too short for a VLM."""

    def count_lines_in_region(
        self, image: Image.Image, x0: float, y0: float, x1: float, y1: float
    ) -> int: ...
