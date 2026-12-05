"""Extraction schema (PRD Appendix A).

Every leaf value is wrapped in :class:`Extracted`, which carries the value, a
confidence and the evidence (page and bounding box) it was read from.

Rules encoded here:

* **Evidence or nothing.** A non-null value without evidence is invalid. The
  pipeline discards such values rather than storing an unsupported guess.
* **Unknown is a valid answer.** ``value=None`` means "not found on the fax".
* Critical fields (PRD section 7) are listed in :data:`CRITICAL_FIELD_PATHS`;
  the eval runner and the router use this list.

Format checks (NPI check digit, ICD-10-CM validity, E.164 phone, ZIP, dates)
are deliberately NOT here. They belong to the validation stage (F5), which
records a validator status per field instead of rejecting the extraction.

Bump :data:`SCHEMA_VERSION` on any change. Every extraction run stores it.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "0.1.0"

CRITICAL_FIELD_PATHS: tuple[str, ...] = (
    "patient.given_name",
    "patient.family_name",
    "patient.birth_date",
    "coverage.member_id",
    "referrer.npi",
    "referral.reason_text",
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BoundingBox(_Strict):
    """Box on a page, normalized to the page size (0.0 to 1.0, origin top-left)."""

    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)


class Evidence(_Strict):
    """Where on the fax a value was read. ``raw_text`` is the text exactly as written."""

    page: int = Field(ge=1, description="1-based page number within the inbound document")
    bbox: BoundingBox
    raw_text: str


class Extracted[T](_Strict):
    """A single extracted value with its confidence and evidence.

    ``value is None`` means not found. A non-null value must have evidence.
    """

    value: T | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence: Evidence | None = None

    @model_validator(mode="after")
    def _evidence_or_nothing(self) -> Self:
        if self.value is not None and self.evidence is None:
            raise ValueError("a value without evidence is not allowed (evidence or nothing)")
        return self


class Sex(StrEnum):
    MALE = "male"
    FEMALE = "female"
    OTHER = "other"
    UNKNOWN = "unknown"


class Priority(StrEnum):
    """Only set from explicit text written by the referrer, never inferred."""

    ROUTINE = "routine"
    URGENT = "urgent"
    STAT = "stat"


class DocType(StrEnum):
    """Page classification labels (F3): 9 document types plus ``other``."""

    REFERRAL_FORM = "referral_form"
    CLINICAL_NOTES = "clinical_notes"
    INSURANCE_CARD = "insurance_card"
    LAB_RESULT = "lab_result"
    PRIOR_AUTH_DECISION = "prior_auth_decision"
    REFILL_REQUEST = "refill_request"
    RECORDS_REQUEST = "records_request"
    COVER_SHEET = "cover_sheet"
    JUNK = "junk"
    OTHER = "other"


class Address(_Strict):
    line: Extracted[str] = Extracted[str]()
    city: Extracted[str] = Extracted[str]()
    state: Extracted[str] = Extracted[str]()
    postal_code: Extracted[str] = Extracted[str]()


class PatientExtraction(_Strict):
    given_name: Extracted[str] = Extracted[str]()
    family_name: Extracted[str] = Extracted[str]()
    birth_date: Extracted[dt.date] = Extracted[dt.date]()
    sex: Extracted[Sex] = Extracted[Sex]()
    phone: Extracted[str] = Extracted[str]()
    address: Address = Address()


class CoverageExtraction(_Strict):
    payer_name: Extracted[str] = Extracted[str]()
    member_id: Extracted[str] = Extracted[str]()
    group_number: Extracted[str] = Extracted[str]()


class ReferrerExtraction(_Strict):
    name: Extracted[str] = Extracted[str]()
    npi: Extracted[str] = Extracted[str]()
    practice: Extracted[str] = Extracted[str]()
    phone: Extracted[str] = Extracted[str]()
    fax: Extracted[str] = Extracted[str]()


class ReferralExtraction(_Strict):
    specialty: Extracted[str] = Extracted[str]()
    service: Extracted[str] = Extracted[str]()
    reason_text: Extracted[str] = Extracted[str]()
    reason_icd10: tuple[Extracted[str], ...] = ()
    priority: Extracted[Priority] = Extracted[Priority]()


class Attachment(_Strict):
    doc_type: DocType
    first_page: int = Field(ge=1)
    last_page: int = Field(ge=1)


class MissingItem(_Strict):
    """A required item that was not found, and the rule that requires it."""

    field_path: str
    rule: str


class ExtractionResult(_Strict):
    """Full output of the extraction stage for one logical referral document."""

    schema_version: str = SCHEMA_VERSION
    patient: PatientExtraction = PatientExtraction()
    coverage: CoverageExtraction = CoverageExtraction()
    referrer: ReferrerExtraction = ReferrerExtraction()
    referral: ReferralExtraction = ReferralExtraction()
    attachments: tuple[Attachment, ...] = ()
    missing: tuple[MissingItem, ...] = ()
