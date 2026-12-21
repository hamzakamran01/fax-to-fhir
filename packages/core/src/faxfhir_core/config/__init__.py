"""Versioned thresholds (docs/AI_DESIGN.md section 5: never inline constants).

``thresholds.json`` ships inside the package. Changing any value means bumping
``version`` and recording the eval delta in DECISIONS.md, like a prompt change.
Every routing decision stores the version it was made with.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ValidatorFactors(_Frozen):
    ok: float = Field(ge=0, le=1)
    warning: float = Field(ge=0, le=1)
    not_checked: float = Field(ge=0, le=1)
    invalid: float = Field(ge=0, le=1)
    missing: float = Field(ge=0, le=1)


class RoutingConfig(_Frozen):
    critical_min_confidence: float = Field(ge=0, le=1)
    highlight_below: float = Field(ge=0, le=1)
    validator_factor: ValidatorFactors
    agreement_factor_no_ocr: float = Field(ge=0, le=1)
    agreement_factor_mismatch: float = Field(ge=0, le=1)
    """Upper limit when the two readers disagree; low enough to highlight the field."""
    classification_min_confidence: float = Field(ge=0, le=1)


class MatchingConfig(_Frozen):
    existing: float = Field(ge=0, le=1)
    possible: float = Field(ge=0, le=1)
    margin: float = Field(ge=0, le=1)


class AgreementConfig(_Frozen):
    agree_at: float = Field(ge=0, le=1)
    confirm_min_confidence: float = Field(ge=0, le=1)
    """An OCR reading less sure than this cannot confirm an identifier."""


class PageQualityConfig(_Frozen):
    refax_below: float = Field(ge=0, le=1)
    legible_word_confidence: float = Field(ge=0, le=1)
    """OCR confidence from which a word counts as read (:mod:`faxfhir_core.legibility`)."""
    legible_share_min: float = Field(ge=0, le=1)
    """A referral page with a smaller share of such words is flagged for a re-fax."""


class SlaHours(_Frozen):
    stat: float = Field(gt=0)
    urgent: float = Field(gt=0)
    routine: float = Field(gt=0)


class Thresholds(_Frozen):
    version: str
    routing: RoutingConfig
    matching: MatchingConfig
    ocr_agreement: AgreementConfig
    page_quality: PageQualityConfig
    sla_hours: SlaHours


@cache
def load_thresholds() -> Thresholds:
    raw = resources.files(__package__).joinpath("thresholds.json").read_text(encoding="utf-8")
    return Thresholds.model_validate(json.loads(raw))
