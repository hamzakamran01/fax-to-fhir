"""The second reader: verdicts, storage, and what a disagreement does to routing."""

from __future__ import annotations

import datetime as dt

from faxfhir_core.prompts import load_prompt
from faxfhir_core.routing import assess_field, route_document
from faxfhir_core.schemas.extraction import (
    BoundingBox,
    CoverageExtraction,
    Evidence,
    Extracted,
    ExtractionResult,
    PatientExtraction,
    ReferrerExtraction,
)
from faxfhir_core.second_read import (
    PROMPT_ID,
    PROMPT_VERSION,
    SECOND_READ_FIELDS,
    IdentifierRead,
    Verdict,
    compare_reads,
    from_json,
    to_json,
)
from faxfhir_core.state import DocumentState
from faxfhir_core.validation import inputs_from_json, inputs_to_json, validate_extraction

BOX = BoundingBox(x0=0.1, y0=0.1, x1=0.4, y1=0.14)


def ex[T](value: T) -> Extracted[T]:
    evidence = Evidence(page=1, bbox=BOX, raw_text=str(value))
    return Extracted[T](value=value, confidence=0.99, evidence=evidence)


RESULT = ExtractionResult(
    patient=PatientExtraction(
        given_name=ex("Aurelia"),
        family_name=ex("O'Marlow"),
        birth_date=ex(dt.date(1961, 4, 2)),
        phone=ex("+1 (413) 555-0142"),
    ),
    coverage=CoverageExtraction(member_id=ex("231991352759")),
    referrer=ReferrerExtraction(npi=ex("1234567893")),
)


def read(**values: str) -> IdentifierRead:
    return IdentifierRead.model_validate({n: values.get(n) for n in SECOND_READ_FIELDS.values()})


def test_verdicts_ignore_formatting_but_not_characters() -> None:
    verdicts = compare_reads(
        RESULT,
        read(
            patient_given_name="AURELIA",
            patient_family_name="OMarlow",
            patient_birth_date="1961-04-02",
            patient_phone="413.555.0142",
            member_id="231491357759",
            group_number="G-100",  # the first read left it empty: nothing to compare
        ),
    )
    assert {p: v.verdict for p, v in verdicts.items()} == {
        "patient.given_name": Verdict.AGREES,
        "patient.family_name": Verdict.AGREES,
        "patient.birth_date": Verdict.AGREES,
        "patient.phone": Verdict.AGREES,
        "coverage.member_id": Verdict.DIFFERS,
        "referrer.npi": Verdict.UNREAD,
    }
    assert verdicts["coverage.member_id"].value == "231491357759"
    assert verdicts["referrer.npi"].value is None
    assert from_json(to_json(verdicts)) == verdicts
    assert to_json(verdicts)["prompt"] == "verify_identifiers/v1"
    assert from_json(None) == {}


def test_accents_are_folded_but_different_letters_still_differ() -> None:
    patient = RESULT.patient.model_copy(update={"family_name": ex("M\u00fcller")})
    result = RESULT.model_copy(update={"patient": patient})
    path = "patient.family_name"
    assert compare_reads(result, read(patient_family_name="Muller"))[path].verdict == "agrees"
    other = compare_reads(result, read(patient_family_name="M\u00f6ller"))
    assert other[path].verdict == "differs"


def test_a_copied_ocr_mistake_is_highlighted() -> None:
    """The case behind ADR 0024: first read and OCR agree on a wrong member ID."""
    verdicts = compare_reads(RESULT, read(member_id="231491357759"))
    inputs = validate_extraction(
        RESULT, ocr_pages={}, today=dt.date(2026, 12, 1), second_read=verdicts
    )
    assert inputs_from_json(inputs_to_json(inputs)) == inputs
    by_path = {i.field_path: assess_field(i) for i in inputs}
    assert by_path["coverage.member_id"].highlight
    assert by_path["coverage.member_id"].reason == "readers_disagree"
    assert by_path["referrer.npi"].reason is None  # unread is not a disagreement
    decision = route_document(
        inputs,
        received_at=dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
        priority=None,
        match_decision=None,
    )
    assert decision.target is DocumentState.NEEDS_ATTENTION
    assert "coverage.member_id:readers_disagree" in decision.reasons


def test_results_stored_before_the_second_read_still_load() -> None:
    inputs = validate_extraction(RESULT, ocr_pages={}, today=dt.date(2026, 12, 1))
    stored = inputs_to_json(inputs)
    for field in stored["fields"]:
        del field["second_read"]
    assert inputs_from_json(stored) == inputs


def test_prompt_ships_and_names_every_field() -> None:
    prompt = load_prompt(PROMPT_ID, PROMPT_VERSION)
    assert all(f"`{name}`" in prompt for name in SECOND_READ_FIELDS.values())
