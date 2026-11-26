"""Where a provider base URL may point (S-3)."""

import pytest

from rewriteocr.engines.remote.urlpolicy import UrlPolicyError, validate_base_url


@pytest.mark.parametrize(
    "raw, url, host, origin",
    [
        ("https://api.openai.com/v1", "https://api.openai.com/v1", "api.openai.com",
         "https://api.openai.com"),
        ("https://API.Example.com:8443/v1/", "https://api.example.com:8443/v1",
         "api.example.com:8443", "https://api.example.com:8443"),
        ("  https://example.com  ", "https://example.com", "example.com", "https://example.com"),
        ("http://localhost:18131/v1", "http://localhost:18131/v1", "localhost:18131",
         "http://localhost:18131"),
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080", "127.0.0.1:8080",
         "http://127.0.0.1:8080"),
        ("http://[::1]:8080/v1", "http://[::1]:8080/v1", "[::1]:8080", "http://[::1]:8080"),
        # https to a private address needs no opt-in: it is encrypted.
        ("https://192.168.1.20/v1", "https://192.168.1.20/v1", "192.168.1.20",
         "https://192.168.1.20"),
    ],
)
def test_accepted_urls_are_normalized(raw, url, host, origin):
    parsed = validate_base_url(raw)
    assert (parsed.url, parsed.host, parsed.origin) == (url, host, origin)


@pytest.mark.parametrize(
    "raw",
    [
        "http://api.openai.com/v1",  # cleartext to a public name
        "http://192.168.1.20:8080/v1",  # private, but no opt-in
        "http://my-desktop.local:8080",  # a name over http could resolve anywhere
        "http://8.8.8.8/v1",
        "ftp://example.com",
        "file:///etc/passwd",
        "example.com/v1",
        "https://",
        "https://user:secret@example.com/v1",
        "https://example.com/v1?key=abc",
        "https://example.com/v1#frag",
        "https://example.com:99999/v1",
        "",
    ],
)
def test_rejected_urls(raw):
    with pytest.raises(UrlPolicyError):
        validate_base_url(raw)


def test_lan_opt_in_allows_http_to_private_ip_literals_only():
    assert validate_base_url("http://192.168.1.20:8080/v1", allow_lan=True).host == (
        "192.168.1.20:8080"
    )
    assert validate_base_url("http://10.0.0.5", allow_lan=True).origin == "http://10.0.0.5"
    for still_refused in ("http://8.8.8.8/v1", "http://my-desktop.local:8080"):
        with pytest.raises(UrlPolicyError):
            validate_base_url(still_refused, allow_lan=True)
