"""The seam between RemoteEngine and one provider's wire format."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RemoteText:
    text: str
    # The model that actually answered, as the provider reports it.
    model_served: str | None = None
    # True when the provider stopped at its output limit.
    truncated: bool = False


class Transport(Protocol):
    def transcribe(
        self, png: bytes, prompt: str, cancel: Callable[[], None]
    ) -> RemoteText:
        """Send one page image and return its text. Raises the Remote*
        errors of engines/base.py; `cancel` raises to abandon the call."""
        ...
