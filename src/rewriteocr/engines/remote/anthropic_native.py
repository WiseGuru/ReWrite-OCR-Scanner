"""Claude through the Anthropic Messages API, using the official SDK."""

from __future__ import annotations

import base64
from collections.abc import Callable

import anthropic

from rewriteocr.engines.base import (
    RemoteAuthError,
    RemoteBadRequestError,
    RemoteEngineError,
    RemoteNetworkError,
    RemoteRateLimitError,
    RemoteRefusalError,
    RemoteServerError,
)
from rewriteocr.engines.remote.transport import RemoteText
from rewriteocr.modelmgr.providers import ProviderSpec

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _retry_after(exc: anthropic.APIStatusError) -> float | None:
    try:
        return max(0.0, float(exc.response.headers.get("retry-after", "")))
    except (TypeError, ValueError):
        return None


def _translate(exc: anthropic.APIError) -> RemoteEngineError | RemoteAuthError:
    """Map the SDK's typed errors onto ours. The SDK's message can echo the
    request, so only the status and class name are kept."""
    name = type(exc).__name__
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return RemoteAuthError(f"Anthropic rejected the API key ({name}).")
    if isinstance(exc, anthropic.RateLimitError):
        return RemoteRateLimitError(
            f"Anthropic is rate limiting requests ({name}).", _retry_after(exc)
        )
    if isinstance(exc, anthropic.APIStatusError):
        if exc.status_code >= 500:
            return RemoteServerError(f"Anthropic failed (HTTP {exc.status_code}, {name}).")
        return RemoteBadRequestError(
            f"Anthropic refused the request (HTTP {exc.status_code}, {name})."
        )
    return RemoteNetworkError(f"No response from Anthropic ({name}).")


class AnthropicTransport:
    def __init__(
        self,
        provider: ProviderSpec,
        model: str,
        api_key: str,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self._provider = provider
        self._model = model
        # Retries belong to RemoteEngine, which applies one policy to every
        # provider; the SDK's own would multiply with it.
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=provider.limits.timeout_s, max_retries=0
        )

    def transcribe(self, png: bytes, prompt: str, cancel: Callable[[], None]) -> RemoteText:
        options = self._provider.options
        request: dict = {
            "model": self._model,
            "max_tokens": self._provider.max_tokens,
            "output_config": {"effort": options["effort"]},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": base64.standard_b64encode(png).decode("ascii"),
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }
        if options["refusal_fallback"]:
            # A declined page is re-run on another Claude model inside the
            # same call; `message.model` then names the one that answered.
            request["betas"] = [_FALLBACK_BETA]
            request["fallbacks"] = "default"
        try:
            with self._client.beta.messages.stream(**request) as stream:
                for _event in stream:
                    cancel()
                message = stream.get_final_message()
        except anthropic.APIError as exc:
            raise _translate(exc) from exc
        if message.stop_reason == "refusal":
            category = getattr(message.stop_details, "category", None) or "unspecified"
            raise RemoteRefusalError(f"Claude declined to transcribe this page ({category}).")
        text = "".join(block.text for block in message.content if block.type == "text")
        return RemoteText(
            text=text,
            model_served=message.model,
            truncated=message.stop_reason == "max_tokens",
        )
