"""Human review rules (PRD F8): editable fields, edit parsing, final values, approval checks.

Pure code. A reviewer's edit never rewrites the model's extraction (which keeps
its evidence); it is stored separately and laid over it, so the record shows
both what the model read and what a human decided.

Values handled here are PHI. Nothing in this module logs.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from faxfhir_core.schemas import ExtractionResult, Priority
from faxfhir_core.schemas.extraction import Sex

ICD10_PATH = "referral.reason_icd10"
MAX_TEXT_LENGTH = 500
MAX_ICD10_CODES = 12


class FieldKind(StrEnum):
    TEXT = "text"
    DATE = "date"
    SEX = "sex"
    PRIORITY = "priority"
    CODES = "codes"


EDITABLE_FIELDS: Mapping[str, FieldKind] = {
    "patient.given_name": FieldKind.TEXT,
    "patient.family_name": FieldKind.TEXT,
    "patient.birth_date": FieldKind.DATE,
    "patient.sex": FieldKind.SEX,
    "patient.phone": FieldKind.TEXT,
    "patient.address.line": FieldKind.TEXT,
    "patient.address.city": FieldKind.TEXT,
    "patient.address.state": FieldKind.TEXT,
    "patient.address.postal_code": FieldKind.TEXT,
    "coverage.payer_name": FieldKind.TEXT,
    "coverage.member_id": FieldKind.TEXT,
    "coverage.group_number": FieldKind.TEXT,
    "referrer.name": FieldKind.TEXT,
    "referrer.npi": FieldKind.TEXT,
    "referrer.practice": FieldKind.TEXT,
    "referrer.phone": FieldKind.TEXT,
    "referrer.fax": FieldKind.TEXT,
    "referral.specialty": FieldKind.TEXT,
    "referral.service": FieldKind.TEXT,
    "referral.reason_text": FieldKind.TEXT,
    ICD10_PATH: FieldKind.CODES,
    "referral.priority": FieldKind.PRIORITY,
}
"""Every field a reviewer can change, with its kind. The ICD-10 list is edited as a whole."""

FinalValue = str | list[str] | None
"""A reviewed value: text (dates as ISO ``YYYY-MM-DD``), a list of codes, or None."""


class EditError(ValueError):
    """An edit that cannot be accepted. ``code`` is a stable reason, safe to log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RejectReason(StrEnum):
    NOT_A_REFERRAL = "not_a_referral"
    DUPLICATE = "duplicate"
    WRONG_RECIPIENT = "wrong_recipient"
    UNREADABLE = "unreadable"
    MISSING_INFORMATION = "missing_information"
    PATIENT_DECLINED = "patient_declined"
    OTHER = "other"


def parse_edit(path: str, raw: object) -> FinalValue:
    """Validate and normalize one reviewer edit. ``None`` or blank clears the field."""
    kind = EDITABLE_FIELDS.get(path)
    if kind is None:
        raise EditError("unknown_field")
    if kind is FieldKind.CODES:
        return _parse_codes(raw)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise EditError("expected_text")
    text = " ".join(raw.split())
    if not text:
        return None
    if len(text) > MAX_TEXT_LENGTH:
        raise EditError("too_long")
    if kind is FieldKind.DATE:
        try:
            return dt.date.fromisoformat(text).isoformat()
        except ValueError:
            raise EditError("invalid_date") from None
    if kind is FieldKind.SEX:
        return _enum_value(Sex, text, "invalid_sex")
    if kind is FieldKind.PRIORITY:
        return _enum_value(Priority, text, "invalid_priority")
    return text


def _enum_value(enum: type[StrEnum], text: str, code: str) -> str:
    try:
        return enum(text.lower()).value
    except ValueError:
        raise EditError(code) from None


def _parse_codes(raw: object) -> list[str] | None:
    if raw is None:
        return None
    items: Sequence[object]
    if isinstance(raw, str):
        items = raw.replace(";", ",").split(",")
    elif isinstance(raw, list):
        items = raw
    else:
        raise EditError("expected_codes")
    codes: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise EditError("expected_codes")
        code = item.strip().upper()
        if not code:
            continue
        if len(code) > 8 or not code[0].isalpha() or not code.replace(".", "").isalnum():
            raise EditError("invalid_icd10")
        if code not in codes:
            codes.append(code)
    if len(codes) > MAX_ICD10_CODES:
        raise EditError("too_many_codes")
    return codes or None


def extracted_values(result: ExtractionResult) -> dict[str, FinalValue]:
    """The model's values for every editable field, in the reviewed-value shape."""
    values: dict[str, FinalValue] = {}
    for path in EDITABLE_FIELDS:
        if path == ICD10_PATH:
            codes = [str(c.value) for c in result.referral.reason_icd10 if c.value]
            values[path] = codes or None
            continue
        node: Any = result
        for part in path.split("."):
            node = getattr(node, part)
        value = node.value
        if value is None:
            values[path] = None
        elif isinstance(value, dt.date):
            values[path] = value.isoformat()
        else:
            values[path] = str(value.value if isinstance(value, StrEnum) else value)
    return values


def final_values(
    result: ExtractionResult, edits: Mapping[str, FinalValue]
) -> dict[str, FinalValue]:
    """Model values with the latest reviewer edit per field laid over them."""
    values = extracted_values(result)
    for path, value in edits.items():
        if path in values:
            values[path] = value
    return values


@dataclass(frozen=True, slots=True)
class PatientChoice:
    """How a segment's patient is written: an existing FHIR Patient id, or a new one."""

    existing_id: str | None = None

    @property
    def is_new(self) -> bool:
        return self.existing_id is None


NEW_PATIENT_REQUIRED = ("patient.given_name", "patient.family_name", "patient.birth_date")
REFERRAL_ANY_OF = ("referral.reason_text", "referral.service", "referral.specialty")


def approval_problems(values: Mapping[str, FinalValue], patient: PatientChoice) -> list[str]:
    """Reason codes that block approval of one segment (empty when it can be approved)."""
    problems = []
    if patient.is_new:
        problems += [f"{path}:required" for path in NEW_PATIENT_REQUIRED if not values.get(path)]
    if not any(values.get(path) for path in REFERRAL_ANY_OF):
        problems.append("referral:reason_or_service_required")
    return problems
