"""Where provider API keys are kept (S-1).

A key lives in the operating system's credential store. Where there is none,
it is held in memory for the session; it is never written to a file.
"""

from __future__ import annotations

from typing import Protocol

import keyring
import keyring.errors
from keyring.backends import fail

from rewriteocr.constants import APP_NAME


class SecretStore(Protocol):
    # False: keys are forgotten when the app closes.
    persistent: bool

    def get(self, account: str) -> str | None: ...

    def set(self, account: str, secret: str) -> None: ...

    def delete(self, account: str) -> None: ...


class MemorySecretStore:
    persistent = False

    def __init__(self) -> None:
        self._secrets: dict[str, str] = {}

    def get(self, account: str) -> str | None:
        return self._secrets.get(account)

    def set(self, account: str, secret: str) -> None:
        self._secrets[account] = secret

    def delete(self, account: str) -> None:
        self._secrets.pop(account, None)


class KeyringSecretStore:
    persistent = True

    def get(self, account: str) -> str | None:
        return keyring.get_password(APP_NAME, account)

    def set(self, account: str, secret: str) -> None:
        keyring.set_password(APP_NAME, account, secret)

    def delete(self, account: str) -> None:
        try:
            keyring.delete_password(APP_NAME, account)
        except keyring.errors.PasswordDeleteError:
            pass  # already absent


def open_secret_store() -> SecretStore:
    """The OS credential store when one answers, else a session-only store."""
    if isinstance(keyring.get_keyring(), fail.Keyring):
        return MemorySecretStore()
    try:
        KeyringSecretStore().get("availability-probe")
    except keyring.errors.KeyringError:
        return MemorySecretStore()
    return KeyringSecretStore()


def key_account(profile_id: str, origin: str) -> str:
    """The credential-store account for a profile's key. The origin is part
    of it, so a key entered for one host is never offered to another."""
    return f"{profile_id}@{origin}"
