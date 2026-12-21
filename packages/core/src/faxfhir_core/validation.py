"""Run the F5 validators over one extraction result (pure, no I/O).

Every extracted field becomes a :class:`~faxfhir_core.routing.FieldInput`: the
model confidence, the validator check for that field (if one applies) and the
OCR agreement between the evidence ``raw_text`` and the OCR words inside the
evidence box. The router (F6) turns these into confidence and review flags.

I/O-bound checks are injected: the ICD-10-CM code set (a frozenset, or None
when not loaded) and the NPPES registry check (a callable, or None).

:func:`inputs_to_json` and :func:`inputs_from_json` store the result in the
database. The JSON holds normalized values (PHI): store it, never log it.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from faxfhir_core.providers import OCRPage
from faxfhir_core.reference.payers import Payer, normalize_payer
from faxfhir_core.routing import FieldInput
from faxfhir_core.schemas.extraction import Extracted, ExtractionResult
from faxfhir_core.second_read import SecondRead, Verdict
from faxfhir_core.validators.agreement import (
    Agreement,
    exact_agreement,
    least_sure_word,
    ocr_agreement,
)
from faxfhir_core.validators.base import Check, Status, ok
from faxfhir_core.validators.fields import (
    check_birth_date,
    check_icd10,
    check_member_id,
    check_npi,
    check_state,
    check_us_phone,
    check_zip,
)

NpiRegistryCheck = Callable[[str, str | None], Check]
"""(npi, referrer name as written) -> registry check."""

VALIDATION_FORMAT = 1
_SECTIONS = ("patient", "coverage", "referrer", "referral")
_BIRTH_DATE = "patient.birth_date"
_PATIENT_NAMES = ("patient.given_name", "patient.family_name")
EXACT_FIELDS = frozenset(
    {
        _BIRTH_DATE,
        "patient.phone",
        "patient.address.postal_code",
        "coverage.member_id",
        "coverage.group_number",
        "referrer.npi",
        "referrer.phone",
        "referrer.fax",
    }
)
"""One wrong character makes these wrong, so "similar to the OCR" is not agreement."""


def is_exact_field(path: str) -> bool:
    return path in EXACT_FIELDS or path.startswith("referral.reason_icd10")


def _agreement(path: str, field: Extracted[Any], page: OCRPage) -> Agreement | None:
    evidence = field.evidence
    if evidence is None:
        return None
    if not is_exact_field(path):
        agreement = ocr_agreement(evidence.raw_text, page.words, evidence.bbox)
        if path not in _PATIENT_NAMES:
            return agreement
        # A wrong letter in a patient's name is as easy to copy from the OCR as a digit.
        sure = least_sure_word(str(field.value), page.words, evidence.bbox)
        return replace(agreement, ocr_confidence=sure)
    # The stored value is what gets written, so it is compared, not the model's quote. Only
    # the birth date differs by design: ISO in the value, as printed in the quote.
    text = evidence.raw_text if path == _BIRTH_DATE else str(field.value)
    return exact_agreement(text, page.words, evidence.bbox)


def iter_fields(result: ExtractionResult) -> Iterator[tuple[str, Extracted[Any]]]:
    """Every extracted leaf with its path; list items get ``[i]`` suffixes."""

    def walk(prefix: str, node: object) -> Iterator[tuple[str, Extracted[Any]]]:
        if isinstance(node, Extracted):
            yield prefix, node
            return
        if isinstance(node, tuple):
            for i, item in enumerate(node):
                yield from walk(f"{prefix}[{i}]", item)
            return
        for name in type(node).model_fields:  # type: ignore[attr-defined]
            yield from walk(f"{prefix}.{name}", getattr(node, name))

    for section in _SECTIONS:
        yield from walk(section, getattr(result, section))


def _text(field: Extracted[Any]) -> str | None:
    if field.value is None:
        return None
    value = field.value
    return value.isoformat() if isinstance(value, dt.date) else str(value)


def _payer_check(text: str | None) -> tuple[Check | None, Payer | None]:
    if text is None:
        return None, None
    payer = normalize_payer(text)
    if payer is None:
        return Check(Status.WARNING, "unknown_payer"), None
    return ok(normalized=payer.id), payer


def validate_extraction(
    result: ExtractionResult,
    *,
    ocr_pages: Mapping[int, OCRPage],
    today: dt.date,
    icd10_codes: Collection[str] | None = None,
    npi_registry: NpiRegistryCheck | None = None,
    second_read: Mapping[str, SecondRead] | None = None,
) -> list[FieldInput]:
    payer_check, payer = _payer_check(_text(result.coverage.payer_name))
    state_text = _text(result.patient.address.state)
    referrer_name = _text(result.referrer.name)

    def check_for(path: str, field: Extracted[Any]) -> Check | None:
        text = _text(field)
        if text is None:
            return None
        if path == "patient.birth_date":
            return check_birth_date(field.value, today=today)
        if path in ("patient.phone", "referrer.phone", "referrer.fax"):
            return check_us_phone(text)
        if path == "patient.address.state":
            return check_state(text)
        if path == "patient.address.postal_code":
            return check_zip(text, state=state_text)
        if path == "coverage.payer_name":
            return payer_check
        if path == "coverage.member_id":
            quote = field.evidence.raw_text if field.evidence else None
            return check_member_id(text, payer, quote=quote)
        if path == "referrer.npi":
            digits = check_npi(text)
            if not digits.passed or npi_registry is None or digits.normalized is None:
                return digits
            return npi_registry(digits.normalized, referrer_name)
        if path.startswith("referral.reason_icd10["):
            return check_icd10(text, code_set=icd10_codes)
        return None

    reads = second_read or {}
    inputs: list[FieldInput] = []
    for path, field in iter_fields(result):
        agreement: Agreement | None = None
        if field.value is not None and field.evidence is not None:
            page = ocr_pages.get(field.evidence.page)
            if page is not None:
                agreement = _agreement(path, field, page)
        inputs.append(
            FieldInput(
                field_path=path,
                has_value=field.value is not None,
                model_confidence=field.confidence,
                check=check_for(path, field),
                agreement=agreement,
                second_read=second.verdict if (second := reads.get(path)) else None,
            )
        )
    return inputs


# --------------------------------------------------------------------------- storage


def inputs_to_json(inputs: Sequence[FieldInput]) -> dict[str, Any]:
    return {
        "format": VALIDATION_FORMAT,
        "fields": [
            {
                "path": f.field_path,
                "has_value": f.has_value,
                "model_confidence": f.model_confidence,
                "check": None
                if f.check is None
                else {
                    "status": f.check.status.value,
                    "code": f.check.code,
                    "normalized": f.check.normalized,
                },
                "agreement": None
                if f.agreement is None
                else {
                    "score": f.agreement.score,
                    "agrees": f.agreement.agrees,
                    "ocr_found": f.agreement.ocr_found,
                    "ocr_confidence": f.agreement.ocr_confidence,
                },
                "second_read": f.second_read.value if f.second_read else None,
            }
            for f in inputs
        ],
    }


def inputs_from_json(data: Mapping[str, Any]) -> list[FieldInput]:
    if data.get("format") != VALIDATION_FORMAT:
        raise ValueError("unsupported validation format")
    out: list[FieldInput] = []
    for f in data["fields"]:
        c, a = f["check"], f["agreement"]
        out.append(
            FieldInput(
                field_path=str(f["path"]),
                has_value=bool(f["has_value"]),
                model_confidence=float(f["model_confidence"]),
                check=None if c is None else Check(Status(c["status"]), c["code"], c["normalized"]),
                agreement=None
                if a is None
                else Agreement(
                    score=float(a["score"]),
                    agrees=bool(a["agrees"]),
                    ocr_found=bool(a["ocr_found"]),
                    # Absent in results stored before thresholds version 4.
                    ocr_confidence=float(a.get("ocr_confidence", 1.0)),
                ),
                # Absent in results stored before the second read existed.
                second_read=Verdict(f["second_read"]) if f.get("second_read") else None,
            )
        )
    return out


def status_counts(inputs: Sequence[FieldInput]) -> dict[str, int]:
    """Counts per validator status (for logs and metrics; no values)."""
    counts: dict[str, int] = {}
    for f in inputs:
        key = "missing" if not f.has_value else (f.check.status.value if f.check else "unchecked")
        counts[key] = counts.get(key, 0) + 1
    return counts
