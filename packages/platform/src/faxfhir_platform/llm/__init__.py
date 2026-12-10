"""LLM adapters for :class:`faxfhir_core.providers.LLMProvider` (ADR 0005).

``FAXFHIR_LLM_PROVIDER`` selects ``openai``, ``bedrock``, ``replay`` or ``rules`` (the
deterministic baseline, ADR 0023; it needs the pipeline's OCR provider).
``FAXFHIR_LLM_RECORD_DIR`` wraps a live provider so every answer is recorded;
``replay`` reads from the same directory and never touches the network.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from faxfhir_core.providers import LLMProvider, OCRProvider
from faxfhir_platform.llm.bedrock_provider import BedrockProvider
from faxfhir_platform.llm.common import LLMError, LLMOutputError, LLMRefusalError, Pricing
from faxfhir_platform.llm.openai_provider import OpenAIProvider
from faxfhir_platform.llm.replay import (
    DirectoryRecordingStore,
    RecordingProvider,
    ReplayMissError,
    ReplayProvider,
)
from faxfhir_platform.llm.rules_provider import RulesProvider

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
    "RulesProvider",
    "build_llm_provider",
    "second_read_enabled",
]

PROVIDERS = ("openai", "bedrock", "replay", "rules")


def _pricing(env: Mapping[str, str]) -> Pricing:
    return Pricing(
        input_per_mtok=float(env.get("FAXFHIR_LLM_PRICE_INPUT_PER_MTOK", "0") or 0),
        output_per_mtok=float(env.get("FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK", "0") or 0),
    )


def second_read_enabled(env: Mapping[str, str]) -> bool:
    """``FAXFHIR_SECOND_READ=on`` adds the independent second read (ADR 0024)."""
    value = env.get("FAXFHIR_SECOND_READ", "").strip().lower()
    if value in ("", "off"):
        return False
    if value != "on":
        raise ValueError("FAXFHIR_SECOND_READ must be on or off")
    if env.get("FAXFHIR_LLM_PROVIDER", "").strip().lower() == "rules":
        raise ValueError("FAXFHIR_SECOND_READ needs a vision model; the rules baseline reads OCR")
    return True


def build_llm_provider(env: Mapping[str, str], *, ocr: OCRProvider | None = None) -> LLMProvider:
    """Build the configured provider. Missing model names or unknown providers fail fast.

    ``ocr`` is the pipeline's (cached) OCR; only the ``rules`` baseline uses it.
    """
    choice = env.get("FAXFHIR_LLM_PROVIDER", "replay").strip().lower() or "replay"
    record_dir = env.get("FAXFHIR_LLM_RECORD_DIR", "").strip()
    if choice == "replay":
        if not record_dir:
            raise ValueError("replay needs FAXFHIR_LLM_RECORD_DIR")
        return ReplayProvider(DirectoryRecordingStore(Path(record_dir)))

    live: LLMProvider
    if choice == "rules":
        if ocr is None:
            raise ValueError("the rules baseline needs the pipeline's OCR provider")
        live = RulesProvider(ocr)
    elif choice == "openai":
        live = OpenAIProvider(
            model=env.get("FAXFHIR_OPENAI_MODEL", ""),
            api_key=env.get("OPENAI_API_KEY") or None,
            pricing=_pricing(env),
            image_detail=env.get("FAXFHIR_OPENAI_IMAGE_DETAIL") or "high",
            reasoning_effort=env.get("FAXFHIR_OPENAI_REASONING_EFFORT") or None,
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
