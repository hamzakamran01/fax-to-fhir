"""Evidence checks that turn the model's draft into an ExtractionResult (F4). Synthetic data."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from faxfhir_core.extraction_draft import (
    UNGROUNDED_FACTOR,
    BoxDraft,
    FieldDraft,
    ReferralDraft,
    attachments_from_labels,
    draft_to_result,
    ground,
)
from faxfhir_core.prompts import load_prompt
from faxfhir_core.providers import OCRPage, OCRWord
from faxfhir_core.schemas import DocType as D
from faxfhir_core.schemas import Priority


def w(text: str, x: float, y: float = 0.1) -> OCRWord:
    return OCRWord(text=text, confidence=0.9, bbox=(x, y, x + 0.1, y + 0.02))


PAGE1 = OCRPage(
    page=1,
    words=[
        w("Patient:", 0.05),
        w("TESTPATIENT,", 0.2),
        w("Alex", 0.35),
        w("DOB:", 0.05, 0.2),
        w("03/14/1961", 0.2, 0.2),
        w("NPI", 0.05, 0.3),
        w("1234567893", 0.2, 0.3),
        w("Member", 0.05, 0.4),
        w("ID:", 0.15, 0.4),
        w("XQH-55012", 0.25, 0.4),
    ],
    engine="fake",
    engine_version="1",
)


def f(
    value: str | None,
    *,
    page: int | None = 1,
    raw: str | None = None,
    conf: float = 0.9,
    box: BoxDraft | None = None,
) -> FieldDraft:
    return FieldDraft(
        value=value,
        confidence=conf,
        page=page if value else None,
        raw_text=raw if raw is not None else value,
        bbox=box,
    )


EMPTY = f(None)


def draft(**over: Any) -> ReferralDraft:
    base: dict[str, Any] = {
        "patient": {
            "given_name": f("Alex"),
            "family_name": f("TESTPATIENT", raw="TESTPATIENT,"),
            "birth_date": f("1961-03-14", raw="03/14/1961"),
            "sex": EMPTY,
            "phone": EMPTY,
            "address": {"line": EMPTY, "city": EMPTY, "state": EMPTY, "postal_code": EMPTY},
        },
        "coverage": {"payer_name": EMPTY, "member_id": f("XQH-55012"), "group_number": EMPTY},
        "referrer": {
            "name": EMPTY,
            "npi": f("1234567893"),
            "practice": EMPTY,
            "phone": EMPTY,
            "fax": EMPTY,
        },
        "referral": {
            "specialty": EMPTY,
            "service": EMPTY,
            "reason_text": EMPTY,
            "reason_icd10": [],
            "priority": EMPTY,
        },
    }
    for path, value in over.items():
        section, field = path.split("__")
        base[section][field] = value
    return ReferralDraft.model_validate(base)


def convert(d: ReferralDraft, labels: dict[int, D] | None = None) -> Any:
    return draft_to_result(d, ocr_pages={1: PAGE1}, page_labels=labels or {1: D.REFERRAL_FORM})


# ------------------------------------------------------------------ grounding


def test_ground_finds_words_ignoring_case_and_punctuation() -> None:
    hit = ground("testpatient", PAGE1.words)
    assert hit is not None
    assert (hit.bbox.x0, hit.bbox.y0) == (0.2, 0.1)


def test_ground_spans_multiple_words() -> None:
    hit = ground("Member ID: XQH-55012", PAGE1.words)
    assert hit is not None
    assert (hit.bbox.x0, round(hit.bbox.x1, 6)) == (0.05, 0.35)


def test_ground_tolerates_one_ocr_slip_but_not_a_different_value() -> None:
    assert ground("XQH-55O12", PAGE1.words) is not None  # O for 0
    assert ground("9876543210", PAGE1.words) is None
    assert ground("", PAGE1.words) is None


# ------------------------------------------------------------------ conversion


def test_grounded_fields_take_ocr_boxes_and_keep_confidence() -> None:
    result, checks = convert(draft())
    assert result.patient.family_name.value == "TESTPATIENT"
    assert result.patient.family_name.confidence == 0.9
    assert result.patient.family_name.evidence.bbox.x0 == 0.2
    assert result.patient.birth_date.value == dt.date(1961, 3, 14)
    assert result.patient.birth_date.evidence.raw_text == "03/14/1961"
    assert [m.field_path for m in result.missing] == ["referral.reason_text"]
    assert {c.outcome for c in checks} == {"grounded", "empty"}


def test_ungrounded_value_keeps_model_box_with_lower_confidence() -> None:
    box = BoxDraft(x0=0.5, y0=0.5, x1=0.7, y1=0.55)
    result, checks = convert(draft(referral__reason_text=f("Knee pain", box=box, conf=0.8)))
    reason = result.referral.reason_text
    assert reason.value == "Knee pain"
    assert reason.confidence == round(0.8 * UNGROUNDED_FACTOR, 4)
    assert reason.evidence.bbox.x0 == 0.5
    assert any(c.path == "referral.reason_text" and c.outcome == "ungrounded" for c in checks)
    assert result.missing == ()


@pytest.mark.parametrize(
    ("field", "outcome"),
    [
        (f("Knee pain", page=7), "dropped_page"),
        (f("Knee pain", box=None), "dropped_box"),
        (f("Knee pain", box=BoxDraft(x0=0.6, y0=0.5, x1=0.4, y1=0.55)), "dropped_box"),
    ],
)
def test_unsupported_values_are_dropped(field: FieldDraft, outcome: str) -> None:
    result, checks = convert(draft(referral__reason_text=field))
    assert result.referral.reason_text.value is None
    assert any(c.path == "referral.reason_text" and c.outcome == outcome for c in checks)
    assert [m.field_path for m in result.missing] == ["referral.reason_text"]


def test_typed_fields_reject_non_canonical_values() -> None:
    result, checks = convert(
        draft(
            patient__birth_date=f("14 March 1961", raw="03/14/1961"),
            patient__sex=f("F", raw="Alex"),
            referral__priority=f("URGENT", raw="Alex"),
        )
    )
    assert result.patient.birth_date.value is None
    assert result.patient.sex.value is None
    assert result.referral.priority.value is Priority.URGENT
    assert sum(c.outcome == "dropped_type" for c in checks) == 2


def test_icd_list_keeps_only_supported_codes() -> None:
    box = BoxDraft(x0=0.1, y0=0.8, x1=0.2, y1=0.82)
    result, _ = convert(draft(referral__reason_icd10=[f("M17.11", box=box), f("Z00.00", page=9)]))
    assert [e.value for e in result.referral.reason_icd10] == ["M17.11"]


def test_attachments_come_from_page_labels() -> None:
    labels = {1: D.REFERRAL_FORM, 2: D.INSURANCE_CARD, 3: D.LAB_RESULT, 4: D.LAB_RESULT}
    assert [(a.doc_type, a.first_page, a.last_page) for a in attachments_from_labels(labels)] == [
        (D.INSURANCE_CARD, 2, 2),
        (D.LAB_RESULT, 3, 4),
    ]


def test_prompt_v1_ships() -> None:
    text = load_prompt("extract_referral", "v1")
    assert "Never guess" in text
    assert "raw_text" in text


def test_a_repaired_member_id_keeps_the_text_that_was_read() -> None:
    box = BoxDraft(x0=0.2, y0=0.4, x1=0.4, y1=0.42)
    result, _ = convert(
        draft(
            coverage__payer_name=f("Humana", box=box),
            coverage__member_id=f("H/49 21643", box=box),
        )
    )
    assert result.coverage.member_id.value == "H14921643"
    assert result.coverage.member_id.evidence.raw_text == "H/49 21643"
