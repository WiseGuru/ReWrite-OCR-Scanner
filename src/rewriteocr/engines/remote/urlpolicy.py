"""Where a remote provider's base URL may point (S-3).

The URL is typed by the user and carries their API key and their pages, so
it is validated against an allowlist of shapes and refused otherwise; it is
never repaired.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit


class UrlPolicyError(ValueError):
    """The base URL is not one this app will send a key or a page to."""


@dataclass(frozen=True)
class BaseUrl:
    url: str  # normalized, no trailing slash
    host: str  # host[:port], shown in consent and stored as provenance
    origin: str  # scheme://host[:port], what a stored key is bound to


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _cleartext_allowed(host: str, allow_lan: bool) -> bool:
    if host == "localhost":
        return True
    address = _ip(host)
    if address is None:
        # A name over http could resolve anywhere; only literals are judged.
        return False
    return address.is_loopback or (allow_lan and address.is_private)


def validate_base_url(raw: str, allow_lan: bool = False) -> BaseUrl:
    """https always; http only to this machine, or to a private-range IP
    literal when the profile opts in to the local network."""
    try:
        parts = urlsplit(raw.strip())
        port = parts.port
    except ValueError as exc:
        raise UrlPolicyError("The URL is not well formed.") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("https", "http") or not host:
        raise UrlPolicyError("The URL must start with https:// and name a host.")
    if parts.username is not None or parts.password is not None:
        raise UrlPolicyError("The URL must not contain a user name or password.")
    if parts.query or parts.fragment:
        raise UrlPolicyError("The URL must not contain a query or fragment.")
    if parts.scheme == "http" and not _cleartext_allowed(host, allow_lan):
        raise UrlPolicyError(
            "Unencrypted http is only allowed for this computer, or for a"
            " local-network IP address when the profile allows it."
        )
    shown_host = f"[{host}]" if ":" in host else host
    netloc = shown_host if port is None else f"{shown_host}:{port}"
    origin = f"{parts.scheme}://{netloc}"
    return BaseUrl(url=origin + parts.path.rstrip("/"), host=netloc, origin=origin)
