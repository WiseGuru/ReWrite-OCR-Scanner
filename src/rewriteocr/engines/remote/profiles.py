"""The user's saved remote provider settings.

A profile (base URL, model name, local-network opt-in) is plain settings.
Its API key is not: the key goes to the secret store, under an account that
includes the URL's origin.
"""

from __future__ import annotations

from typing import Any, Protocol

from rewriteocr.engines.remote.engine import RemoteSelection
from rewriteocr.engines.remote.secrets import SecretStore, key_account
from rewriteocr.engines.remote.urlpolicy import UrlPolicyError, validate_base_url
from rewriteocr.modelmgr.providers import ProviderSpec, get_provider

_SETTINGS_KEY = "remote_profiles"


class ProfileError(ValueError):
    """A profile cannot be saved as entered. The message is for the user."""


class _Settings(Protocol):
    def get(self, key: str, default: Any = None) -> Any: ...

    def set(self, key: str, value: Any) -> None: ...


class RemoteProfiles:
    def __init__(
        self, settings: _Settings, secrets: SecretStore, providers: list[ProviderSpec]
    ) -> None:
        self._settings = settings
        self.secrets = secrets
        self.providers = providers

    def _stored(self) -> dict[str, dict]:
        stored = self._settings.get(_SETTINGS_KEY, {})
        return stored if isinstance(stored, dict) else {}

    def profile(self, provider_id: str) -> dict:
        """The saved profile, or the provider's defaults when none is saved."""
        provider = get_provider(provider_id, self.providers)
        saved = self._stored().get(provider_id, {})
        return {
            "base_url": saved.get("base_url") or provider.default_base_url,
            "model": saved.get("model") or provider.default_model,
            "allow_lan": bool(saved.get("allow_lan", False)),
        }

    def _account(self, provider_id: str) -> str | None:
        profile = self.profile(provider_id)
        try:
            url = validate_base_url(profile["base_url"], profile["allow_lan"])
        except UrlPolicyError:
            return None
        return key_account(provider_id, url.origin)

    def has_key(self, provider_id: str) -> bool:
        account = self._account(provider_id)
        return account is not None and bool(self.secrets.get(account))

    def save(
        self,
        provider_id: str,
        base_url: str,
        model: str,
        allow_lan: bool,
        api_key: str | None,
    ) -> None:
        """Validate and store a profile. `api_key` None keeps the stored key;
        a key stored for a different origin is deleted, never carried over."""
        provider = get_provider(provider_id, self.providers)
        if not provider.base_url_editable:
            base_url, allow_lan = provider.default_base_url, False
        try:
            url = validate_base_url(base_url, allow_lan)
        except UrlPolicyError as exc:
            raise ProfileError(str(exc)) from exc
        model = model.strip()
        if not model:
            raise ProfileError("Enter the name of the model to use.")
        new_account = key_account(provider_id, url.origin)
        old_account = self._account(provider_id)
        if old_account is not None and old_account != new_account:
            self.secrets.delete(old_account)
        if api_key:
            self.secrets.set(new_account, api_key)
        stored = dict(self._stored())
        stored[provider_id] = {"base_url": url.url, "model": model, "allow_lan": allow_lan}
        self._settings.set(_SETTINGS_KEY, stored)

    def remove(self, provider_id: str) -> None:
        account = self._account(provider_id)
        if account is not None:
            self.secrets.delete(account)
        stored = dict(self._stored())
        stored.pop(provider_id, None)
        self._settings.set(_SETTINGS_KEY, stored)

    def selection(self, provider_id: str) -> RemoteSelection | None:
        """The saved profile as a run's selection, or None when it is not
        usable: never saved, a URL the policy refuses, or a missing key for a
        provider that needs one."""
        if provider_id not in self._stored():
            return None
        provider = get_provider(provider_id, self.providers)
        profile = self.profile(provider_id)
        account = self._account(provider_id)
        if account is None or not profile["model"]:
            return None
        api_key = self.secrets.get(account) or ""
        # Only a server the user runs themselves may have no key.
        if not api_key and not provider.base_url_editable:
            return None
        return RemoteSelection(
            provider, profile["base_url"], profile["model"], api_key, profile["allow_lan"]
        )

    def configured(self) -> list[RemoteSelection]:
        selections = (self.selection(provider.id) for provider in self.providers)
        return [s for s in selections if s is not None]
