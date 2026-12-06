"""Ground truth for one generated document (docs/EVALS.md section 1).

Labels are exact because they come from the same source records that render
the document. Values are plain (no confidence, no evidence); the scorer compares
them with the pipeline's :class:`faxfhir_core.schemas.ExtractionResult` through
the shared dotted field paths (``patient.given_name`` and so on).

``None`` means "not on the fax": the correct extraction is also ``None``. A
generator that deliberately leaves a field off (edge-case tier) records it here
as ``None`` and lists it in ``expected_missing``.
"""

from __future__ import annotations

import datetime as dt
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, DocType, Priority, Sex

GROUND_TRUTH_VERSION = "1"


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PatientTruth(_Frozen):
    given_name: str | None
    family_name: str | None
    birth_date: dt.date | None
    sex: Sex | None
    phone: str | None
    address_line: str | None
    city: str | None
    state: str | None
    postal_code: str | None


class CoverageTruth(_Frozen):
    payer_name: str | None
    """As printed on the fax (may be an alias)."""
    payer_id: str | None
    """Canonical id the normalizer must reach (``payer:...``), or None if unknown."""
    member_id: str | None
    group_number: str | None


class ReferrerTruth(_Frozen):
    name: str | None
    npi: str | None
    practice: str | None
    phone: str | None
    fax: str | None


class ReferralTruth(_Frozen):
    specialty: str | None
    service: str | None
    reason_text: str | None
    reason_icd10: tuple[str, ...]
    priority: Priority | None


class ReferralCase(_Frozen):
    """Everything a single referral says. A packet may contain several."""

    case_id: str
    synthea_patient_id: str | None = None
    """Link back to the Synthea record (synthetic; used for patient-match evals)."""
    patient: PatientTruth
    coverage: CoverageTruth
    referrer: ReferrerTruth
    referral: ReferralTruth

    def field_values(self) -> dict[str, str | None]:
        """Flatten to dotted paths matching the extraction schema. Dates as ISO strings."""
        p, c, r, ref = self.patient, self.coverage, self.referrer, self.referral
        values: dict[str, object] = {
            "patient.given_name": p.given_name,
            "patient.family_name": p.family_name,
            "patient.birth_date": p.birth_date,
            "patient.sex": p.sex,
            "patient.phone": p.phone,
            "patient.address.line": p.address_line,
            "patient.address.city": p.city,
            "patient.address.state": p.state,
            "patient.address.postal_code": p.postal_code,
            "coverage.payer_name": c.payer_name,
            "coverage.member_id": c.member_id,
            "coverage.group_number": c.group_number,
            "referrer.name": r.name,
            "referrer.npi": r.npi,
            "referrer.practice": r.practice,
            "referrer.phone": r.phone,
            "referrer.fax": r.fax,
            "referral.specialty": ref.specialty,
            "referral.service": ref.service,
            "referral.reason_text": ref.reason_text,
            "referral.priority": ref.priority,
        }
        return {path: _plain(value) for path, value in values.items()}


def _plain(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


class PageTruth(_Frozen):
    page_no: int = Field(ge=1)
    doc_type: DocType
    case_id: str | None
    """Which referral case the page belongs to (packet splitting). None for junk or cover."""


class DocumentTruth(_Frozen):
    version: str = GROUND_TRUTH_VERSION
    document_id: str
    tier: str
    layout: str
    seed: int
    pages: tuple[PageTruth, ...]
    cases: tuple[ReferralCase, ...]
    expected_missing: tuple[str, ...] = ()
    """Critical field paths intentionally absent (edge cases), per the first case."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        numbers = [p.page_no for p in self.pages]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("pages must be numbered 1..n in order")
        case_ids = {c.case_id for c in self.cases}
        if len(case_ids) != len(self.cases):
            raise ValueError("duplicate case_id")
        unknown = {p.case_id for p in self.pages if p.case_id is not None} - case_ids
        if unknown:
            raise ValueError(f"pages reference unknown cases: {sorted(unknown)}")
        bad = set(self.expected_missing) - set(CRITICAL_FIELD_PATHS)
        if bad:
            raise ValueError(f"expected_missing must be critical field paths: {sorted(bad)}")
        return self
