"""Validators applied to an extraction result (F5). Synthetic values only."""

from __future__ import annotations

import datetime as dt

from faxfhir_core.providers import OCRPage, OCRWord
from faxfhir_core.routing import assess_field, route_document
from faxfhir_core.schemas.extraction import (
    BoundingBox,
    CoverageExtraction,
    Evidence,
    Extracted,
    ExtractionResult,
    PatientExtraction,
    ReferralExtraction,
    ReferrerExtraction,
)
from faxfhir_core.validation import (
    inputs_from_json,
    inputs_to_json,
    iter_fields,
    status_counts,
    validate_extraction,
)
from faxfhir_core.validators.base import Check, Status

TODAY = dt.date(2026, 12, 6)
BOX = BoundingBox(x0=0.1, y0=0.1, x1=0.3, y1=0.12)


def ex[T](value: T, raw: str | None = None, conf: float = 0.95) -> Extracted[T]:
    return Extracted[T](
        value=value,
        confidence=conf,
        evidence=Evidence(page=1, bbox=BOX, raw_text=raw if raw is not None else str(value)),
    )


PAGE = OCRPage(
    page=1,
    words=[OCRWord("1234567893", 0.9, (0.1, 0.1, 0.3, 0.12))],
    engine="fake",
    engine_version="1",
)


def result(**over: object) -> ExtractionResult:
    base = ExtractionResult(
        patient=PatientExtraction(
            given_name=ex("Alex"),
            family_name=ex("TESTPATIENT"),
            birth_date=ex(dt.date(1961, 3, 14), raw="03/14/1961"),
            phone=ex("(617) 555-0142"),
        ),
        coverage=CoverageExtraction(payer_name=ex("Medicare"), member_id=ex("1EG4TE5MK73")),
        referrer=ReferrerExtraction(name=ex("Dr. Robin Quill"), npi=ex("1234567893")),
        referral=ReferralExtraction(
            reason_text=ex("Right knee pain"),
            reason_icd10=(ex("M17.11"), ex("Q99.99")),
        ),
    )
    return base.model_copy(update=over)


def by_path(inputs: list) -> dict:  # type: ignore[type-arg]
    return {f.field_path: f for f in inputs}


def test_iter_fields_covers_every_leaf_with_list_indexes() -> None:
    paths = [p for p, _ in iter_fields(result())]
    assert "patient.address.postal_code" in paths
    assert paths.count("referral.reason_icd10[0]") == 1
    assert "referral.reason_icd10[1]" in paths
    assert len(paths) == len(set(paths))


def test_validators_are_applied_per_field() -> None:
    codes = frozenset({"M1711"})
    inputs = by_path(
        validate_extraction(result(), ocr_pages={1: PAGE}, today=TODAY, icd10_codes=codes)
    )
    assert inputs["patient.birth_date"].check.status is Status.OK
    assert inputs["patient.phone"].check.normalized == "+16175550142"
    assert inputs["coverage.payer_name"].check.normalized == "payer:medicare"
    assert inputs["coverage.member_id"].check.status is Status.OK
    assert inputs["referrer.npi"].check.normalized == "1234567893"
    assert inputs["referral.reason_icd10[0]"].check.status is Status.OK
    assert inputs["referral.reason_icd10[1]"].check.code == "unknown_code"
    assert inputs["referral.reason_text"].check is None
    assert inputs["patient.sex"].has_value is False
    assert inputs["patient.sex"].check is None


def test_agreement_uses_ocr_words_in_the_evidence_box() -> None:
    inputs = by_path(validate_extraction(result(), ocr_pages={1: PAGE}, today=TODAY))
    assert inputs["referrer.npi"].agreement is not None
    assert inputs["referrer.npi"].agreement.agrees is True
    assert inputs["patient.family_name"].agreement.agrees is False  # box holds the NPI
    no_ocr = by_path(validate_extraction(result(), ocr_pages={}, today=TODAY))
    assert no_ocr["referrer.npi"].agreement is None


def test_registry_runs_only_after_a_valid_check_digit() -> None:
    calls: list[tuple[str, str | None]] = []

    def registry(npi: str, name: str | None) -> Check:
        calls.append((npi, name))
        return Check(Status.INVALID, "not_registered")

    inputs = by_path(
        validate_extraction(result(), ocr_pages={}, today=TODAY, npi_registry=registry)
    )
    assert inputs["referrer.npi"].check.code == "not_registered"
    assert calls == [("1234567893", "Dr. Robin Quill")]

    calls.clear()
    bad = result(referrer=ReferrerExtraction(npi=ex("1234567890")))
    inputs = by_path(validate_extraction(bad, ocr_pages={}, today=TODAY, npi_registry=registry))
    assert inputs["referrer.npi"].check.code == "bad_check_digit"
    assert calls == []


def test_unknown_payer_is_a_warning_and_member_id_not_checked() -> None:
    odd = result(
        coverage=CoverageExtraction(payer_name=ex("Acme Health Co-op"), member_id=ex("ZZ-1"))
    )
    inputs = by_path(validate_extraction(odd, ocr_pages={}, today=TODAY))
    assert inputs["coverage.payer_name"].check.code == "unknown_payer"
    assert inputs["coverage.member_id"].check.status is Status.NOT_CHECKED


def test_json_round_trip_and_routing() -> None:
    inputs = validate_extraction(result(), ocr_pages={1: PAGE}, today=TODAY)
    restored = inputs_from_json(inputs_to_json(inputs))
    assert restored == inputs
    assert status_counts(inputs)["missing"] > 0
    decision = route_document(
        restored,
        received_at=dt.datetime(2026, 12, 6, 9, tzinfo=dt.UTC),
        priority=None,
        match_decision=None,
    )
    assert decision.fields  # routing accepts stored inputs as is


def test_a_repaired_member_id_is_always_highlighted() -> None:
    """Even when the OCR shows the repaired value with full confidence."""
    page = OCRPage(1, [OCRWord("H14921643", 0.99, (0.1, 0.1, 0.3, 0.12))], "fake", "1")
    for quote, code, highlight in (
        ("H/49 21643", "repaired_characters", True),
        ("Member ID: H149 21643", "ok", False),
    ):
        coverage = CoverageExtraction(
            payer_name=ex("Humana"), member_id=ex("H14921643", raw=quote, conf=1.0)
        )
        field = by_path(
            validate_extraction(result(coverage=coverage), ocr_pages={1: page}, today=TODAY)
        )["coverage.member_id"]
        assert field.check.code == code
        assert assess_field(field).highlight is highlight


def test_a_name_the_ocr_only_guessed_is_highlighted() -> None:
    def flagged(name_confidence: float) -> bool:
        words = [
            OCRWord("Patient:", 0.2, (0.1, 0.1, 0.15, 0.12)),  # a badly read label is no doubt
            OCRWord("Rubig", name_confidence, (0.16, 0.1, 0.3, 0.12)),
        ]
        patient = PatientExtraction(given_name=ex("Rubig", conf=1.0))
        inputs = validate_extraction(
            result(patient=patient), ocr_pages={1: OCRPage(1, words, "fake", "1")}, today=TODAY
        )
        return assess_field(by_path(inputs)["patient.given_name"]).highlight

    assert flagged(0.35)
    assert not flagged(0.9)
