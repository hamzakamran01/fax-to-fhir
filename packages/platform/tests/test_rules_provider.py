"""The rules baseline behind the LLMProvider interface. All data is synthetic."""

from __future__ import annotations

from pathlib import Path

import pytest

from faxfhir_core.baseline import BASELINE_VERSION
from faxfhir_core.classification import PROMPT_ID as CLASSIFY_PROMPT_ID
from faxfhir_core.classification import PacketClassification
from faxfhir_core.extraction_draft import PROMPT_ID as EXTRACT_PROMPT_ID
from faxfhir_core.extraction_draft import ReferralDraft
from faxfhir_core.providers import LLMProvider, OCRPage, OCRWord, PageImage
from faxfhir_core.schemas import DocType
from faxfhir_platform.llm import (
    LLMError,
    LLMOutputError,
    RecordingProvider,
    RulesProvider,
    build_llm_provider,
)


def _words(text: str, y: float) -> list[OCRWord]:
    words, x = [], 0.07
    for token in text.split(" "):
        width = 0.009 * len(token)
        words.append(OCRWord(token, 0.95, (x, y, x + width, y + 0.008)))
        x += width + 0.009
    return words


PAGE = [
    *_words("OUTPATIENT REFERRAL FORM", 0.05),
    *_words("Patient name: Kayleen Swift", 0.10),
    *_words("DOB: 05/17/2012", 0.12),
    *_words("NPI: 1665876037", 0.30),
]


class StubOCR:
    """Returns fixed words per page image and counts calls."""

    name = "tesseract"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        self.calls += 1
        return OCRPage(page=page, words=PAGE, engine="tesseract", engine_version="5.3.4")


def _ask[M: ReferralDraft | PacketClassification](
    provider: LLMProvider, prompt_id: str, schema: type[M]
) -> tuple[M, object]:
    return provider.extract(
        prompt_id=prompt_id,
        prompt_version="v1",
        pages=[PageImage(page=1, png=b"png-bytes")],
        ocr_text="ignored",
        output_schema=schema,
    )


def test_classifies_and_extracts_offline_at_no_cost() -> None:
    ocr = StubOCR()
    provider = RulesProvider(ocr)
    assert isinstance(provider, LLMProvider)
    labels, usage = _ask(provider, CLASSIFY_PROMPT_ID, PacketClassification)
    assert [p.doc_type for p in labels.pages] == [DocType.REFERRAL_FORM]
    draft, usage = _ask(provider, EXTRACT_PROMPT_ID, ReferralDraft)
    assert draft.patient.family_name.value == "Swift"
    assert draft.patient.birth_date.value == "2012-05-17"
    assert draft.referrer.npi.value == "1665876037"
    assert usage.model == BASELINE_VERSION  # type: ignore[attr-defined]
    assert usage.cost_usd == 0.0  # type: ignore[attr-defined]
    assert ocr.calls == 2


def test_unknown_prompt_schema_mismatch_and_missing_images() -> None:
    provider = RulesProvider(StubOCR())
    with pytest.raises(LLMError):
        _ask(provider, "summarize_fax", ReferralDraft)
    with pytest.raises(LLMOutputError):
        _ask(provider, CLASSIFY_PROMPT_ID, ReferralDraft)
    with pytest.raises(LLMError):
        provider.extract(
            prompt_id=EXTRACT_PROMPT_ID,
            prompt_version="v1",
            pages=[PageImage(page=1, png=b"")],
            ocr_text="",
            output_schema=ReferralDraft,
        )


def test_factory_builds_rules_with_the_pipeline_ocr(tmp_path: Path) -> None:
    ocr = StubOCR()
    assert isinstance(build_llm_provider({"FAXFHIR_LLM_PROVIDER": "rules"}, ocr=ocr), RulesProvider)
    recorded = build_llm_provider(
        {"FAXFHIR_LLM_PROVIDER": "rules", "FAXFHIR_LLM_RECORD_DIR": str(tmp_path)}, ocr=ocr
    )
    assert isinstance(recorded, RecordingProvider)
    with pytest.raises(ValueError, match="OCR"):
        build_llm_provider({"FAXFHIR_LLM_PROVIDER": "rules"})
