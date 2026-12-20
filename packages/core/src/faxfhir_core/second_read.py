"""Independent second read of identifiers (ADR 0024).

The main extraction sees the OCR text, so it can copy an OCR mistake, and the
OCR agreement check then confirms the copy. The second reader gets the page
images only. :func:`compare_reads` compares both answers in code.

A disagreement highlights the field for the reviewer. The second value is kept as
a hint and never replaces the first: a person decides which one is right.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from faxfhir_core.schemas import ExtractionResult

PROMPT_ID = "verify_identifiers"
PROMPT_VERSION = "v1"


class IdentifierRead(BaseModel):
    """What the second reader returns. Every field is required and nullable (strict output)."""

    model_config = ConfigDict(extra="forbid")

    patient_given_name: str | None
    patient_family_name: str | None
    patient_birth_date: str | None = Field(description="ISO YYYY-MM-DD")
    patient_phone: str | None
    member_id: str | None
    group_number: str | None
    referrer_npi: str | None
    referrer_phone: str | None
    referrer_fax: str | None


def nothing_read() -> IdentifierRead:
    """The answer of a reader that could not read: every field stays unconfirmed."""
    return IdentifierRead.model_validate(dict.fromkeys(IdentifierRead.model_fields))


SECOND_READ_FIELDS: Mapping[str, str] = {
    "patient.given_name": "patient_given_name",
    "patient.family_name": "patient_family_name",
    "patient.birth_date": "patient_birth_date",
    "patient.phone": "patient_phone",
    "coverage.member_id": "member_id",
    "coverage.group_number": "group_number",
    "referrer.npi": "referrer_npi",
    "referrer.phone": "referrer_phone",
    "referrer.fax": "referrer_fax",
}
"""Extraction field path to the second reader's field."""

_PHONES = frozenset({"patient.phone", "referrer.phone", "referrer.fax"})


class Verdict(StrEnum):
    AGREES = "agrees"
    DIFFERS = "differs"
    UNREAD = "unread"
    """The second reader returned nothing: not confirmed, and not a disagreement."""


@dataclass(frozen=True, slots=True)
class SecondRead:
    verdict: Verdict
    value: str | None
    """The second reader's value when it differs, as a hint for the reviewer. PHI."""


def _key(path: str, value: str) -> str:
    """Comparable form: accents folded, every letter and digit of any script kept."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    key = "".join(c for c in decomposed if c.isalnum())
    return key[-10:] if path in _PHONES else key


def _first_value(result: ExtractionResult, path: str) -> str | None:
    node: Any = result
    for part in path.split("."):
        node = getattr(node, part)
    value = node.value
    if value is None:
        return None
    return value.isoformat() if isinstance(value, dt.date) else str(value)


def compare_reads(result: ExtractionResult, read: IdentifierRead) -> dict[str, SecondRead]:
    """Verdict per field the first read filled. Case, spaces and punctuation are ignored."""
    verdicts: dict[str, SecondRead] = {}
    for path, name in SECOND_READ_FIELDS.items():
        first = _first_value(result, path)
        if first is None:
            continue  # an empty field is already visible to the reviewer
        second = (getattr(read, name) or "").strip()
        if not _key(path, second):
            verdicts[path] = SecondRead(Verdict.UNREAD, None)
        elif _key(path, first) == _key(path, second):
            verdicts[path] = SecondRead(Verdict.AGREES, None)
        else:
            verdicts[path] = SecondRead(Verdict.DIFFERS, second)
    return verdicts


def to_json(verdicts: Mapping[str, SecondRead]) -> dict[str, Any]:
    """Stored form; names the prompt, so a verdict can always be traced to what was asked."""
    return {
        "prompt": f"{PROMPT_ID}/{PROMPT_VERSION}",
        "fields": {p: {"verdict": v.verdict.value, "value": v.value} for p, v in verdicts.items()},
    }


def from_json(data: Mapping[str, Any] | None) -> dict[str, SecondRead]:
    fields = (data or {}).get("fields", {})
    return {p: SecondRead(Verdict(v["verdict"]), v["value"]) for p, v in fields.items()}
