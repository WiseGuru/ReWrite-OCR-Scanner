"""The one way a raw-HTTP transport talks to a provider (S-4, S-8).

No redirect is ever followed: urllib would re-send the Authorization header
to wherever a redirect points. Every response is read through a byte cap,
and every status is mapped onto the remote error taxonomy without quoting
the body.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable

from rewriteocr.engines.base import (
    RemoteAuthError,
    RemoteBadRequestError,
    RemoteNetworkError,
    RemoteRateLimitError,
    RemoteResponseError,
    RemoteServerError,
    error_type,
)

_CHUNK = 64 * 1024
_ERROR_BODY_CAP = 16 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # urllib then raises the 3xx as an HTTPError


_opener = urllib.request.build_opener(_NoRedirect)


def _retry_after(headers) -> float | None:
    try:
        return max(0.0, float(headers.get("retry-after", "")))
    except (TypeError, ValueError):
        return None


def status_error(status: int, body: bytes, headers) -> Exception:
    """The error for a non-2xx status. Carries the status and the provider's
    error type only."""
    detail = f"HTTP {status}, {error_type(body)}"
    if status in (401, 403):
        return RemoteAuthError(f"The provider rejected the API key ({detail}).")
    if status == 429:
        return RemoteRateLimitError(
            f"The provider is rate limiting requests ({detail}).", _retry_after(headers)
        )
    if 300 <= status < 400:
        return RemoteResponseError(
            f"The provider answered with a redirect, which is never followed ({detail})."
        )
    if status >= 500:
        return RemoteServerError(f"The provider failed ({detail}).")
    return RemoteBadRequestError(f"The provider refused the request ({detail}).")


def post_json(
    url: str,
    headers: dict[str, str],
    payload: dict,
    *,
    timeout_s: float,
    max_response_bytes: int,
    cancel: Callable[[], None],
) -> dict:
    """POST `payload` and return the decoded JSON object. `cancel` is called
    between chunks of the response and raises to abandon the request."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with _opener.open(request, timeout=timeout_s) as response:
            chunks: list[bytes] = []
            total = 0
            while chunk := response.read(_CHUNK):
                cancel()
                total += len(chunk)
                if total > max_response_bytes:
                    raise RemoteResponseError(
                        f"The response exceeded {max_response_bytes} bytes and was dropped."
                    )
                chunks.append(chunk)
    except urllib.error.HTTPError as exc:
        raise status_error(exc.code, exc.read(_ERROR_BODY_CAP), exc.headers) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RemoteNetworkError(
            f"No response from the provider ({type(exc).__name__})."
        ) from exc
    try:
        body = json.loads(b"".join(chunks))
    except ValueError as exc:
        raise RemoteResponseError("The response was not valid JSON.") from exc
    if not isinstance(body, dict):
        raise RemoteResponseError("The response was not a JSON object.")
    return body
