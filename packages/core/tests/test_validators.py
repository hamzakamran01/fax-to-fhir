import datetime as dt

import pytest

from faxfhir_core.providers import OCRWord
from faxfhir_core.reference.payers import payer_by_id
from faxfhir_core.schemas.extraction import BoundingBox
from faxfhir_core.validators.agreement import (
    exact_agreement,
    levenshtein,
    ocr_agreement,
    similarity,
    words_in_box,
)
from faxfhir_core.validators.base import Status
from faxfhir_core.validators.fields import (
    check_birth_date,
    check_icd10,
    check_member_id,
    check_npi,
    check_state,
    check_us_phone,
    check_zip,
    load_icd10_order_file,
    normalize_icd10,
)

TODAY = dt.date(2026, 12, 5)


# ------------------------------------------------------------------ dates


@pytest.mark.parametrize(
    ("value", "status", "code"),
    [
        (dt.date(1961, 4, 2), Status.OK, "ok"),
        (TODAY, Status.OK, "ok"),
        (dt.date(2027, 1, 1), Status.INVALID, "future_date"),
        (dt.date(1890, 1, 1), Status.INVALID, "implausible_age"),
        (dt.date(1915, 1, 1), Status.WARNING, "very_old"),
        (None, Status.MISSING, "missing"),
    ],
)
def test_birth_date(value: dt.date | None, status: Status, code: str) -> None:
    check = check_birth_date(value, today=TODAY)
    assert (check.status, check.code) == (status, code)


# ------------------------------------------------------------------ phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("(617) 555-0142", "+16175550142"),
        ("617.555.0142", "+16175550142"),
        ("1-617-555-0142", "+16175550142"),
        ("+1 617 555 0142 ext. 12", "+16175550142"),
        ("617-555-0142 x4", "+16175550142"),
    ],
)
def test_phone_normalizes_to_e164(raw: str, expected: str) -> None:
    check = check_us_phone(raw)
    assert (check.status, check.normalized) == (Status.OK, expected)


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("555-0142", "wrong_length"),
        ("(117) 555-0142", "not_nanp"),
        ("(617) 055-0142", "not_nanp"),
        ("(911) 555-0142", "service_code"),
        ("(617) 411-0142", "service_code"),
    ],
)
def test_phone_rejects(raw: str, code: str) -> None:
    check = check_us_phone(raw)
    assert (check.status, check.code) == (Status.INVALID, code)
    assert check.normalized is None


def test_phone_missing() -> None:
    assert check_us_phone("   ").status is Status.MISSING


# ------------------------------------------------------------------ ZIP and state


def test_state_codes() -> None:
    assert check_state(" ma ").normalized == "MA"
    assert check_state("Massachusetts").code == "unknown_state"
    assert check_state(None).status is Status.MISSING


@pytest.mark.parametrize(
    ("raw", "state", "status", "normalized"),
    [
        ("01103", "MA", Status.OK, "01103"),
        ("02139-4307", "MA", Status.OK, "02139-4307"),
        ("021394307", None, Status.OK, "02139-4307"),
        ("94105", "MA", Status.WARNING, "94105"),
        ("94105", "CA", Status.OK, "94105"),
        ("10001", "NY", Status.OK, "10001"),
    ],
)
def test_zip(raw: str, state: str | None, status: Status, normalized: str) -> None:
    check = check_zip(raw, state=state)
    assert (check.status, check.normalized) == (status, normalized)


@pytest.mark.parametrize(("raw", "code"), [("1234", "bad_format"), ("00000", "placeholder_zip")])
def test_zip_rejects(raw: str, code: str) -> None:
    assert check_zip(raw).code == code


# ------------------------------------------------------------------ ICD-10-CM

ORDER_FILE = [
    "00001 A00     0 Cholera                                                      Cholera",
    "00002 A000    1 Cholera due to Vibrio cholerae 01, biovar cholerae           Cholera",
    "12345 E11     0 Type 2 diabetes mellitus                                     T2DM",
    "12346 E119    1 Type 2 diabetes mellitus without complications               T2DM",
    "12347 I10     1 Essential (primary) hypertension                             HTN",
    "short",
]


def test_icd10_normalization() -> None:
    assert normalize_icd10("e119") == "E11.9"
    assert normalize_icd10(" E11.9 ") == "E11.9"
    assert normalize_icd10("I10") == "I10"
    assert normalize_icd10("U07.1") is None  # U codes are reserved for special use
    assert normalize_icd10("11.9") is None


def test_icd10_order_file_keeps_billable_codes_only() -> None:
    assert load_icd10_order_file(ORDER_FILE) == frozenset({"A000", "E119", "I10"})


def test_icd10_checks() -> None:
    codes = load_icd10_order_file(ORDER_FILE)
    assert check_icd10("E11.9", code_set=codes).status is Status.OK
    assert check_icd10("E11", code_set=codes).code == "unknown_code"  # category, not billable
    assert check_icd10("E11.9").status is Status.NOT_CHECKED
    assert check_icd10("hello").code == "bad_format"
    assert check_icd10(None).status is Status.MISSING


# ------------------------------------------------------------------ identifiers


def test_npi_checks() -> None:
    assert check_npi("1234-567-893").normalized == "1234567893"
    assert check_npi("1234567890").code == "bad_check_digit"
    assert check_npi("12345abc93").code == "bad_format"


def test_member_id_checks() -> None:
    aetna = payer_by_id("payer:aetna")
    assert check_member_id("w123 456 789", aetna).normalized == "W123456789"
    assert check_member_id("123456789", aetna).code == "unexpected_shape"
    assert check_member_id("ABC", None).status is Status.NOT_CHECKED


# ------------------------------------------------------------------ OCR agreement

BOX = BoundingBox(x0=0.10, y0=0.20, x1=0.50, y1=0.25)
WORDS = [
    OCRWord(text="DOB:", confidence=0.99, bbox=(0.11, 0.21, 0.16, 0.24)),
    OCRWord(text="04/02/1961", confidence=0.97, bbox=(0.17, 0.21, 0.30, 0.24)),
    OCRWord(text="Phone", confidence=0.99, bbox=(0.60, 0.21, 0.66, 0.24)),  # outside the box
]


def test_levenshtein_and_similarity() -> None:
    assert levenshtein("kitten", "sitting") == 3
    assert levenshtein("", "abc") == 3
    assert similarity("O'Marlow", "omarlow") == 1.0
    assert similarity("", "") == 1.0


def test_words_in_box_reads_only_inside_words() -> None:
    assert words_in_box(WORDS, BOX) == "DOB: 04/02/1961"


def test_agreement_accepts_value_inside_labelled_box() -> None:
    result = ocr_agreement("04/02/1961", WORDS, BOX)
    assert result.agrees
    assert result.ocr_found


def test_agreement_flags_mismatch_and_empty_box() -> None:
    assert not ocr_agreement("07/12/1999", WORDS, BOX).agrees
    empty = BoundingBox(x0=0.8, y0=0.8, x1=0.9, y1=0.9)
    result = ocr_agreement("anything", WORDS, empty)
    assert (result.agrees, result.ocr_found, result.score) == (False, False, 0.0)


def _box_words(*texts: str) -> list[OCRWord]:
    step = 0.38 / len(texts)
    return [
        OCRWord(text=t, confidence=0.9, bbox=(0.11 + i * step, 0.21, 0.10 + (i + 1) * step, 0.24))
        for i, t in enumerate(texts)
    ]


def test_one_wrong_digit_is_not_agreement_for_an_identifier() -> None:
    words = _box_words("231491357759")
    assert ocr_agreement("231491357750", words, BOX).agrees  # 92 percent similar
    result = exact_agreement("231491357750", words, BOX)
    assert not result.agrees
    assert result.ocr_found


def test_exact_agreement_ignores_labels_and_punctuation_only() -> None:
    assert exact_agreement("(413) 555-0100", _box_words("Phone:", "(413)", "555-0100"), BOX).agrees
    assert exact_agreement("W123", _box_words("ID:W123"), BOX).agrees
    assert not exact_agreement("45678", _box_words("12345678"), BOX).agrees  # part of a number
    assert not exact_agreement("9IU3YS6TUO7", _box_words("9IU3YS6TU07"), BOX).agrees  # O for 0


def test_exact_agreement_reports_the_least_sure_word_it_used() -> None:
    words = [
        OCRWord(text="ID:", confidence=0.2, bbox=(0.11, 0.21, 0.15, 0.24)),
        OCRWord(text="365", confidence=0.9, bbox=(0.16, 0.21, 0.25, 0.24)),
        OCRWord(text="564721293", confidence=0.38, bbox=(0.26, 0.21, 0.45, 0.24)),
    ]
    result = exact_agreement("365 564721293", words, BOX)
    assert result.agrees
    assert result.ocr_confidence == 0.38  # the label's 0.2 does not count
