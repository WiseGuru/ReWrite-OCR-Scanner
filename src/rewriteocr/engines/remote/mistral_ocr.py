"""Mistral's document OCR endpoint. It takes no prompt: the service decides
how a page becomes Markdown."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable

from rewriteocr.engines.base import RemoteResponseError
from rewriteocr.engines.remote.http import post_json
from rewriteocr.engines.remote.transport import RemoteText
from rewriteocr.modelmgr.providers import ProviderSpec

# Pictures the service cut out of the page come back as links to files this
# app never receives, e.g. ![img-0.jpeg](img-0.jpeg).
_IMAGE_PLACEHOLDER = re.compile(r"!\[(img-\d+\.\w+)\]\(\1\)\n?")


class MistralOcrTransport:
    def __init__(self, provider: ProviderSpec, base_url: str, model: str, api_key: str) -> None:
        self._provider = provider
        self._url = f"{base_url}/ocr"
        self._model = model
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def transcribe(self, png: bytes, prompt: str, cancel: Callable[[], None]) -> RemoteText:
        data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        payload = {
            "model": self._model,
            "document": {"type": "image_url", "image_url": data_url},
        }
        limits = self._provider.limits
        body = post_json(
            self._url, self._headers, payload,
            timeout_s=limits.timeout_s,
            max_response_bytes=limits.max_response_bytes,
            cancel=cancel,
        )
        pages = body.get("pages")
        if not isinstance(pages, list) or not pages:
            raise RemoteResponseError("The response had no pages in it.")
        texts = [page.get("markdown") if isinstance(page, dict) else None for page in pages]
        if not all(isinstance(text, str) for text in texts):
            raise RemoteResponseError("A page in the response had no Markdown.")
        served = body.get("model")
        return RemoteText(
            text=_IMAGE_PLACEHOLDER.sub("", "\n\n".join(texts)),
            model_served=served if isinstance(served, str) else None,
        )
