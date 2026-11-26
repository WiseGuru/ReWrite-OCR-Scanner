"""Remote provider registry: the `providers` array of the manifest.

A provider is a hosted OCR service the user reaches with their own key. Its
prompts, size limits and request options live in the manifest for the same
reason a local model's sampling does: nothing downstream hardcodes them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from rewriteocr.core.models import Capabilities
from rewriteocr.modelmgr.manifest import (
    ManifestError,
    PreprocessSpec,
    PromptSpec,
    load_raw_manifest,
)

Adapter = Literal["openai_compat", "anthropic", "mistral_ocr"]
ADAPTERS: tuple[str, ...] = ("openai_compat", "anthropic", "mistral_ocr")


@dataclass(frozen=True)
class ProviderLimits:
    max_image_bytes: int
    max_response_bytes: int
    timeout_s: float
    max_retries: int


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    display_name: str
    description: str
    adapter: Adapter
    # Empty with base_url_editable: the user must supply the URL.
    default_base_url: str
    base_url_editable: bool
    # Empty: the user must name the model.
    default_model: str
    data_policy_url: str
    capabilities: Capabilities
    preprocess: PreprocessSpec
    prompt: PromptSpec
    limits: ProviderLimits
    max_tokens: int
    # Adapter-specific request settings, read by that adapter alone.
    options: dict[str, Any] = field(default_factory=dict)


def _parse_provider(raw: dict) -> ProviderSpec:
    try:
        if raw["adapter"] not in ADAPTERS:
            raise ManifestError(f"Provider {raw['id']} names unknown adapter {raw['adapter']}.")
        return ProviderSpec(
            id=raw["id"],
            display_name=raw["display_name"],
            description=raw["description"],
            adapter=raw["adapter"],
            default_base_url=raw["default_base_url"],
            base_url_editable=bool(raw["base_url_editable"]),
            default_model=raw["default_model"],
            data_policy_url=raw["data_policy_url"],
            capabilities=Capabilities(**raw["capabilities"]),
            preprocess=PreprocessSpec(**raw["preprocess"]),
            prompt=PromptSpec(**raw["prompt"]),
            limits=ProviderLimits(**raw["limits"]),
            max_tokens=int(raw["max_tokens"]),
            options=dict(raw.get("options", {})),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ManifestError(f"Malformed provider entry {raw.get('id', '?')}: {exc}") from exc


def load_providers() -> list[ProviderSpec]:
    return [_parse_provider(p) for p in load_raw_manifest().get("providers", [])]


def get_provider(provider_id: str, providers: list[ProviderSpec] | None = None) -> ProviderSpec:
    for provider in providers if providers is not None else load_providers():
        if provider.id == provider_id:
            return provider
    raise ManifestError(f"Unknown provider id: {provider_id}")
