"""OpenAI chat completions, as spoken by OpenAI and by compatible servers
(OpenRouter, llama-server, and others)."""

from __future__ import annotations

import base64
from collections.abc import Callable

from rewriteocr.engines.base import RemoteResponseError
from rewriteocr.engines.remote.http import post_json
from rewriteocr.engines.remote.transport import RemoteText
from rewriteocr.modelmgr.providers import ProviderSpec


class OpenAICompatTransport:
    def __init__(self, provider: ProviderSpec, base_url: str, model: str, api_key: str) -> None:
        self._provider = provider
        self._url = f"{base_url}/chat/completions"
        self._model = model
        # A server on the user's own network often needs no key.
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def transcribe(self, png: bytes, prompt: str, cancel: Callable[[], None]) -> RemoteText:
        data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            self._provider.options["max_tokens_field"]: self._provider.max_tokens,
        }
        limits = self._provider.limits
        body = post_json(
            self._url, self._headers, payload,
            timeout_s=limits.timeout_s,
            max_response_bytes=limits.max_response_bytes,
            cancel=cancel,
        )
        try:
            choice = body["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RemoteResponseError("The response had no completion in it.") from exc
        if not isinstance(text, str):
            raise RemoteResponseError("The completion was not text.")
        served = body.get("model")
        return RemoteText(
            text=text,
            model_served=served if isinstance(served, str) else None,
            truncated=choice.get("finish_reason") == "length",
        )
