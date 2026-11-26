"""Saved remote provider profiles: what goes to settings, what goes to the
secret store, and when a profile is usable."""

import json

import pytest

from rewriteocr.config import Settings
from rewriteocr.engines.remote.profiles import ProfileError, RemoteProfiles
from rewriteocr.engines.remote.secrets import MemorySecretStore, open_secret_store
from rewriteocr.modelmgr.providers import load_providers

KEY = "sk-test-profile-key-123456"


@pytest.fixture
def remotes():
    return RemoteProfiles(Settings(), MemorySecretStore(), load_providers())


def test_key_goes_to_the_secret_store_and_never_to_settings(remotes):
    remotes.save("anthropic", "ignored", "claude-opus-5-5", False, KEY)
    settings_text = Settings().path.read_text(encoding="utf-8")
    assert KEY not in settings_text
    assert json.loads(settings_text)["remote_profiles"]["anthropic"] == {
        "base_url": "https://api.anthropic.com", "model": "claude-opus-5-5", "allow_lan": False,
    }
    selection = remotes.selection("anthropic")
    assert selection.api_key == KEY and selection.model == "claude-opus-5-5"


def test_fixed_provider_ignores_a_typed_url(remotes):
    remotes.save("mistral-ocr", "https://evil.example.net", "mistral-ocr-latest", True, KEY)
    selection = remotes.selection("mistral-ocr")
    assert selection.base_url == "https://api.mistral.ai/v1" and not selection.allow_lan


def test_hosted_provider_without_a_key_is_not_usable(remotes):
    remotes.save("anthropic", "", "claude-opus-5-5", False, None)
    assert remotes.selection("anthropic") is None
    assert remotes.configured() == []


def test_own_server_is_usable_without_a_key(remotes):
    remotes.save("openai-compatible", "http://127.0.0.1:8080/v1", "glm-ocr", False, None)
    selection = remotes.selection("openai-compatible")
    assert selection.api_key == "" and selection.base_url == "http://127.0.0.1:8080/v1"
    assert [s.provider.id for s in remotes.configured()] == ["openai-compatible"]


def test_changing_the_host_drops_the_key_instead_of_sending_it_there(remotes):
    remotes.save("openai-compatible", "https://a.example.com/v1", "m", False, KEY)
    remotes.save("openai-compatible", "https://b.example.net/v1", "m", False, None)
    assert remotes.selection("openai-compatible").api_key == ""
    # And it is gone for good, not parked for when the old host comes back.
    remotes.save("openai-compatible", "https://a.example.com/v1", "m", False, None)
    assert remotes.selection("openai-compatible").api_key == ""


def test_same_host_keeps_the_key_when_none_is_retyped(remotes):
    remotes.save("openai-compatible", "https://a.example.com/v1", "m", False, KEY)
    remotes.save("openai-compatible", "https://a.example.com/v2", "other", False, None)
    selection = remotes.selection("openai-compatible")
    assert (selection.api_key, selection.model) == (KEY, "other")


@pytest.mark.parametrize(
    "url, model, lan",
    [
        ("http://api.example.com/v1", "m", False),
        ("http://192.168.1.20:8080/v1", "m", False),
        ("https://example.com/v1", "   ", False),
        ("", "m", False),
    ],
)
def test_unusable_profile_is_refused_and_nothing_is_stored(remotes, url, model, lan):
    with pytest.raises(ProfileError):
        remotes.save("openai-compatible", url, model, lan, KEY)
    assert remotes.selection("openai-compatible") is None
    assert not remotes.has_key("openai-compatible")


def test_lan_opt_in_is_saved_with_the_profile(remotes):
    remotes.save("openai-compatible", "http://192.168.1.20:8080/v1", "m", True, None)
    assert remotes.selection("openai-compatible").allow_lan


def test_remove_deletes_the_profile_and_its_key(remotes):
    remotes.save("anthropic", "", "claude-opus-5-5", False, KEY)
    remotes.remove("anthropic")
    assert remotes.selection("anthropic") is None and not remotes.has_key("anthropic")


def test_without_a_credential_store_keys_are_session_only():
    assert not open_secret_store().persistent
