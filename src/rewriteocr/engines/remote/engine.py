"""OCREngine over a remote provider.

Everything that must behave the same for every provider lives here: the
image size cap, the retry policy, provenance, and the truncation notice. A
transport contributes only its wire format.
"""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from PIL import Image

from rewriteocr.core.models import (
    Capabilities,
    PageHints,
    PageResult,
    RegionHints,
    RegionResult,
)
from rewriteocr.engines.base import (
    RemoteBadRequestError,
    RemoteNetworkError,
    RemoteRateLimitError,
    RemoteServerError,
)
from rewriteocr.engines.remote.anthropic_native import AnthropicTransport
from rewriteocr.engines.remote.mistral_ocr import MistralOcrTransport
from rewriteocr.engines.remote.openai_compat import OpenAICompatTransport
from rewriteocr.engines.remote.transport import RemoteText, Transport
from rewriteocr.engines.remote.urlpolicy import BaseUrl, validate_base_url
from rewriteocr.modelmgr.providers import ProviderSpec

log = logging.getLogger("rewriteocr.remote")

_RETRYABLE = (RemoteRateLimitError, RemoteServerError, RemoteNetworkError)
BACKOFF_BASE_S = 2.0
# A provider may ask for a long wait; past this the page fails instead.
MAX_RETRY_WAIT_S = 60.0
# How often a retry wait looks for a cancel request.
_WAIT_SLICE_S = 0.5


@dataclass(frozen=True)
class RemoteSelection:
    """One run's choice of remote provider, as the user configured it."""

    provider: ProviderSpec
    base_url: str
    model: str
    # Kept out of repr so the key cannot reach a log or a traceback.
    api_key: str = field(repr=False)
    allow_lan: bool = False

    def validated_url(self) -> BaseUrl:
        return validate_base_url(self.base_url, self.allow_lan)


def build_transport(selection: RemoteSelection) -> Transport:
    provider, url = selection.provider, selection.validated_url()
    if provider.adapter == "anthropic":
        return AnthropicTransport(provider, selection.model, selection.api_key)
    if provider.adapter == "mistral_ocr":
        return MistralOcrTransport(provider, url.url, selection.model, selection.api_key)
    return OpenAICompatTransport(provider, url.url, selection.model, selection.api_key)


class RemoteEngine:
    def __init__(
        self,
        provider: ProviderSpec,
        host: str,
        transport: Transport,
        cancel: Callable[[], None],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.provider = provider
        self.engine_id = f"remote:{provider.id}@{host}"
        self._transport = transport
        self._cancel = cancel
        self._sleep = sleep

    def capabilities(self) -> Capabilities:
        return self.provider.capabilities

    def extract_page(self, image: Image.Image, hints: PageHints) -> PageResult:
        started = time.monotonic()
        answer = self._transcribe(image, self.provider.prompt.page)
        return PageResult(
            markdown=answer.text.strip(), engine_id=self.engine_id,
            duration_s=time.monotonic() - started, model_id=answer.model_served,
            truncated=answer.truncated,
        )

    def extract_region(self, image: Image.Image, hints: RegionHints) -> RegionResult:
        prompt = self.provider.prompt
        started = time.monotonic()
        answer = self._transcribe(image, prompt.table if hints.kind == "table" else prompt.region)
        return RegionResult(
            markdown=answer.text.strip(), engine_id=self.engine_id,
            duration_s=time.monotonic() - started, model_id=answer.model_served,
            truncated=answer.truncated,
        )

    def _wait(self, seconds: float) -> None:
        """Sleep in slices so a cancel request is not held up by a backoff."""
        remaining = seconds
        while remaining > 0:
            self._cancel()
            self._sleep(min(_WAIT_SLICE_S, remaining))
            remaining -= _WAIT_SLICE_S

    def _encode(self, image: Image.Image) -> bytes:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        png = buffer.getvalue()
        limit = self.provider.limits.max_image_bytes
        if len(png) > limit:
            raise RemoteBadRequestError(
                f"The page image is {len(png)} bytes, over this provider's {limit} byte limit."
            )
        return png

    def _transcribe(self, image: Image.Image, prompt: str) -> RemoteText:
        png = self._encode(image)
        attempt = 0
        while True:
            self._cancel()
            try:
                return self._transport.transcribe(png, prompt, self._cancel)
            except _RETRYABLE as exc:
                attempt += 1
                wait = getattr(exc, "retry_after_s", None)
                if wait is None:
                    wait = BACKOFF_BASE_S * 2 ** (attempt - 1)
                if attempt > self.provider.limits.max_retries or wait > MAX_RETRY_WAIT_S:
                    raise
                log.warning(
                    "Remote call failed (%s); retry %d in %.0fs",
                    type(exc).__name__, attempt, wait,
                )
                self._wait(wait)
