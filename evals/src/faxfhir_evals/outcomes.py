"""What the pipeline produced for one eval document, in a form the scorer can read.

The eval runner fills a :class:`DocumentOutcome` per document; :mod:`faxfhir_evals.metrics`
compares it with :class:`~faxfhir_evals.ground_truth.DocumentTruth`. Outcomes are
plain data (JSON round trip) so a run can be stored, compared and re-scored
without running the pipeline again. They hold synthetic values only.
"""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from faxfhir_core.matching import MatchDecision
from faxfhir_core.schemas import DocType, ExtractionResult
from faxfhir_core.state import DocumentState

OUTCOME_FORMAT = "1"


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PageOutcome(_Frozen):
    page_no: int = Field(ge=1)
    doc_type: DocType | None
    confidence: float | None = None
    segment_no: int | None = None
    """Segment the page was assigned to (None for cover sheets and junk)."""
    needs_refax: bool = False


class FieldFlag(_Frozen):
    """The router's view of one field: how sure, and whether a reviewer is pointed at it."""

    confidence: float
    highlight: bool
    reason: str | None = None


class SegmentOutcome(_Frozen):
    segment_no: int = Field(ge=1)
    pages: tuple[int, ...]
    result: ExtractionResult
    fields: dict[str, FieldFlag] = Field(default_factory=dict)
    """Routing assessment per field path."""
    match_decision: MatchDecision | None = None
    match_fhir_id: str | None = None
    """Best candidate when the decision is ``existing``."""


class DocumentOutcome(_Frozen):
    format: str = OUTCOME_FORMAT
    document_id: str
    tier: str
    profile: str = ""
    """Degradation profile of the document (``fax_standard``, ``scan``, ...)."""
    pages: tuple[PageOutcome, ...] = ()
    segments: tuple[SegmentOutcome, ...] = ()
    target: DocumentState | None = None
    """Where routing sent the document (None if the pipeline failed)."""
    reasons: tuple[str, ...] = ()
    stage_ms: dict[str, float] = Field(default_factory=dict)
    """Wall time per stage in milliseconds (prepare, ocr, classify, extract, ...)."""
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    """Exception class name when the pipeline failed for this document. Never a message."""

    @classmethod
    def failed(cls, document_id: str, tier: str, error: BaseException) -> Self:
        return cls(document_id=document_id, tier=tier, error=type(error).__name__)

    @property
    def total_ms(self) -> float:
        return sum(self.stage_ms.values())
