"""LLM adapters for :class:`faxfhir_core.providers.LLMProvider` (ADR 0005).

``FAXFHIR_LLM_PROVIDER`` selects ``openai``, ``bedrock`` or ``replay``.
``FAXFHIR_LLM_RECORD_DIR`` wraps a live provider so every answer is recorded;
``replay`` reads from the same directory and never touches the network.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from faxfhir_core.providers import LLMProvider
from faxfhir_platform.llm.bedrock_provider import BedrockProvider
from faxfhir_platform.llm.common import LLMError, LLMOutputError, LLMRefusalError, Pricing
from faxfhir_platform.llm.openai_provider import OpenAIProvider
from faxfhir_platform.llm.replay import (
    DirectoryRecordingStore,
    RecordingProvider,
    ReplayMissError,
    ReplayProvider,
)

__all__ = [
    "BedrockProvider",
    "DirectoryRecordingStore",
    "LLMError",
    "LLMOutputError",
    "LLMRefusalError",
    "OpenAIProvider",
    "Pricing",
    "RecordingProvider",
    "ReplayMissError",
    "ReplayProvider",
    "build_llm_provider",
]

PROVIDERS = ("openai", "bedrock", "replay")


def _pricing(env: Mapping[str, str]) -> Pricing:
    return Pricing(
        input_per_mtok=float(env.get("FAXFHIR_LLM_PRICE_INPUT_PER_MTOK", "0") or 0),
        output_per_mtok=float(env.get("FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK", "0") or 0),
    )


def build_llm_provider(env: Mapping[str, str]) -> LLMProvider:
    """Build the configured provider. Missing model names or unknown providers fail fast."""
    choice = env.get("FAXFHIR_LLM_PROVIDER", "replay").strip().lower() or "replay"
    record_dir = env.get("FAXFHIR_LLM_RECORD_DIR", "").strip()
    if choice == "replay":
        if not record_dir:
            raise ValueError("replay needs FAXFHIR_LLM_RECORD_DIR")
        return ReplayProvider(DirectoryRecordingStore(Path(record_dir)))

    live: LLMProvider
    if choice == "openai":
        live = OpenAIProvider(
            model=env.get("FAXFHIR_OPENAI_MODEL", ""),
            api_key=env.get("OPENAI_API_KEY") or None,
            pricing=_pricing(env),
        )
    elif choice == "bedrock":
        live = BedrockProvider(
            model_id=env.get("FAXFHIR_BEDROCK_MODEL_ID", ""),
            region_name=env.get("AWS_REGION") or None,
            pricing=_pricing(env),
        )
    else:
        raise ValueError(f"FAXFHIR_LLM_PROVIDER must be one of {PROVIDERS}")
    if record_dir:
        return RecordingProvider(live, DirectoryRecordingStore(Path(record_dir)))
    return live
