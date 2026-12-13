"""The deterministic baseline behind the :class:`LLMProvider` interface (ADR 0023).

``FAXFHIR_LLM_PROVIDER=rules`` answers the two model prompts with layout rules
over OCR words (:mod:`faxfhir_core.baseline`): no key, no network, no cost.
The pipeline then runs end to end on a fresh clone, and the eval gets a
baseline a model has to beat.

The interface hands a provider page images, as it does a vision model. This
provider reads them through the same cached OCR the pipeline uses, so the
words are the ones the classify stage already stored (a cache hit, keyed by
page hash) and evidence grounding finds every quoted value.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from pydantic import BaseModel

from faxfhir_core.baseline import BASELINE_VERSION, classify_pages, extract_referral
from faxfhir_core.classification import PROMPT_ID as CLASSIFY_PROMPT_ID
from faxfhir_core.extraction_draft import PROMPT_ID as EXTRACT_PROMPT_ID
from faxfhir_core.providers import LLMUsage, OCRPage, OCRProvider, PageImage
from faxfhir_platform.llm.common import LLMError, LLMOutputError


class RulesProvider:
    """Answers ``classify_page`` and ``extract_referral`` with rules. Free and offline."""

    name = "rules"

    def __init__(self, ocr: OCRProvider) -> None:
        self._ocr = ocr

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        del prompt_version, ocr_text  # rules read OCR words, not the prompt or flat text
        started = time.perf_counter()
        words = self._read(pages)
        answer: BaseModel
        if prompt_id == CLASSIFY_PROMPT_ID:
            answer = classify_pages(words)
        elif prompt_id == EXTRACT_PROMPT_ID:
            answer = extract_referral(words)
        else:
            raise LLMError("the rules baseline has no answer for this prompt")
        if not isinstance(answer, output_schema):
            raise LLMOutputError("the rules baseline answer does not match the requested schema")
        usage = LLMUsage(
            model=BASELINE_VERSION,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
        return answer, usage

    def _read(self, pages: Sequence[PageImage]) -> list[OCRPage]:
        if any(not p.png for p in pages):
            raise LLMError("the rules baseline needs the page images")
        return [self._ocr.recognize(page=p.page, png=p.png) for p in pages]
