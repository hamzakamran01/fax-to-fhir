"""Rule-based baseline: label geometry, parsing, extraction and classification.

Pages are built word by word with boxes, the way OCR returns them. All names,
numbers and addresses are synthetic.
"""

from __future__ import annotations

import datetime as dt

import pytest

from faxfhir_core.baseline import classify_pages, extract_referral
from faxfhir_core.baseline.extract import parse_date, parse_icd, parse_npi, parse_sex, split_name
from faxfhir_core.baseline.layout import is_rule_artifact
from faxfhir_core.classification import split_packet
from faxfhir_core.extraction_draft import draft_to_result
from faxfhir_core.providers import OCRPage, OCRWord
from faxfhir_core.schemas import DocType

CHAR = 0.009
"""Width of one character in normalized page units."""
HEIGHT = 0.008


def page(rows: list[tuple[float, list[tuple[float, str]]]], number: int = 1) -> OCRPage:
    """Rows of (y, [(x, text), ...]); each text is split into words laid out left to right."""
    words: list[OCRWord] = []
    for y, cells in rows:
        for x, text in cells:
            cursor = x
            for token in text.split(" "):
                width = CHAR * len(token)
                words.append(OCRWord(token, 0.95, (cursor, y, cursor + width, y + HEIGHT)))
                cursor += width + CHAR
    return OCRPage(page=number, words=words, engine="tesseract", engine_version="5.3.4")


# A boxed form: labels in capitals above their values, several boxes per row.
BOXED = page(
    [
        (0.04, [(0.07, "12/01/2026 14:24 FROM: (617) 555-0145 Lakeside Pediatrics")]),
        (0.07, [(0.07, "OUTPATIENT REFERRAL FORM")]),
        (0.14, [(0.07, "PATIENT INFORMATION")]),
        (0.16, [(0.07, "LAST NAME"), (0.30, "FIRST NAME"), (0.55, "DATE OF BIRTH"), (0.80, "SEX")]),
        (0.17, [(0.07, "Swift"), (0.30, "Kayleen"), (0.55, "2012-05-17"), (0.80, "Female")]),
        (0.20, [(0.07, "STREET ADDRESS"), (0.40, "CITY"), (0.62, "STATE"), (0.80, "ZIP")]),
        (
            0.21,
            [(0.07, "574 Keebler Crossing"), (0.40, "Springfield"), (0.62, "MA"), (0.80, "01109")],
        ),
        (0.24, [(0.07, "PHONE")]),
        (0.25, [(0.07, "(978) 555-0199")]),
        (0.31, [(0.07, "INSURANCE CARRIER"), (0.40, "MEMBER ID"), (0.70, "GROUP #")]),
        (0.32, [(0.07, "Humana"), (0.40, "H33412328"), (0.70, "10350-518")]),
        (
            0.38,
            [(0.07, "REFERRED TO (SPECIALTY)"), (0.40, "SERVICE REQUESTED"), (0.70, "PRIORITY")],
        ),
        (0.39, [(0.07, "Dermatology"), (0.40, "Consult"), (0.70, "Urgent")]),
        (0.42, [(0.07, "REASON FOR REFERRAL"), (0.55, "DIAGNOSIS (ICD-10)")]),
        (0.43, [(0.07, "Plaque psoriasis on elbows"), (0.55, "L40,0")]),
        (0.47, [(0.07, "REFERRING PROVIDER")]),
        (0.49, [(0.07, "PROVIDER NAME"), (0.40, "NPI")]),
        (0.50, [(0.07, "Yusuf Sorensen, MD"), (0.40, "1665876037")]),
        (0.53, [(0.07, "PRACTICE"), (0.40, "PHONE"), (0.70, "FAX")]),
        (0.54, [(0.07, "Lakeside Pediatrics"), (0.40, "(339) 555-0161"), (0.70, "(617) 555-0145")]),
    ]
)


def test_garbled_capital_headers_are_still_labels() -> None:
    """OCR misreads one letter of a printed header ("CIRST NAME", "DATEL OF BIRTH").

    The header must still count as a label, or it is read as the value next to it.
    """
    garbled = page(
        [
            (0.16, [(0.07, "LAST NAME"), (0.40, "CIRST NAME"), (0.61, "DATEL OF BIRTH")]),
            (0.17, [(0.07, "Thompson"), (0.40, "Pamela"), (0.61, "12/22/1998")]),
        ]
    )
    p = extract_referral([garbled]).patient
    assert (p.family_name.value, p.given_name.value) == ("Thompson", "Pamela")
    assert p.birth_date.value == "1998-12-22"


def test_lowercase_words_near_a_label_are_not_labels() -> None:
    """Only capitals get the one-edit tolerance: a value one letter off a label stays a value."""
    form = page([(0.16, [(0.07, "Practice:"), (0.25, "Fast Name Clinic")])])
    assert extract_referral([form]).referrer.practice.value == "Fast Name Clinic"


def test_boxed_form_reads_every_field() -> None:
    draft = extract_referral([BOXED])
    p, c, r, ref = draft.patient, draft.coverage, draft.referrer, draft.referral
    assert (p.given_name.value, p.family_name.value) == ("Kayleen", "Swift")
    assert p.birth_date.value == "2012-05-17"
    assert p.sex.value == "female"
    assert p.phone.value == "(978) 555-0199"
    assert p.address.line.value == "574 Keebler Crossing"
    assert (p.address.city.value, p.address.state.value) == ("Springfield", "MA")
    assert p.address.postal_code.value == "01109"
    assert (c.payer_name.value, c.member_id.value, c.group_number.value) == (
        "Humana",
        "H33412328",
        "10350-518",
    )
    assert r.name.value == "Yusuf Sorensen, MD"
    assert r.npi.value == "1665876037"
    assert (r.phone.value, r.fax.value) == ("(339) 555-0161", "(617) 555-0145")
    assert ref.specialty.value == "Dermatology"
    assert ref.priority.value == "urgent"
    assert ref.reason_text.value == "Plaque psoriasis on elbows"
    assert [code.value for code in ref.reason_icd10] == ["L40.0"]


def test_every_value_is_grounded_in_the_ocr() -> None:
    draft = extract_referral([BOXED])
    result, checks = draft_to_result(
        draft, ocr_pages={1: BOXED}, page_labels={1: DocType.REFERRAL_FORM}
    )
    outcomes = {c.outcome for c in checks if c.outcome != "empty"}
    assert outcomes == {"grounded"}
    assert result.missing == ()
    assert result.patient.family_name.evidence is not None
    assert result.patient.family_name.evidence.bbox.y0 == pytest.approx(0.17)


INLINE = page(
    [
        (0.10, [(0.07, "REFERRAL ORDER (OUTGOING)")]),
        (0.16, [(0.07, "Name"), (0.29, "Nader, Eliseo")]),
        (0.18, [(0.07, "DOB:"), (0.29, "03/25/1974")]),
        (0.20, [(0.07, "Sex:"), (0.29, "M")]),
        (0.22, [(0.07, "Home phone:"), (0.29, "(781) 555-0109")]),
        (0.24, [(0.07, "Address:"), (0.29, "257 Wiza Forge")]),
        (0.26, [(0.29, "Revere, MA 02151")]),
        (0.30, [(0.07, "Primary payer:")]),
        (0.32, [(0.07, "ORDER DETAILS")]),
        (0.34, [(0.07, "Specialty:"), (0.29, "Orthopedics")]),
        (0.36, [(0.07, "Diagnoses:"), (0.29, "M17,.11")]),
        (0.42, [(0.07, "Provider:"), (0.29, "Zoe Bhatt, PA-C")]),
        (0.44, [(0.07, "NPI:"), (0.29, "1351161553")]),
        (0.46, [(0.07, "Phone:"), (0.29, "(508) 555-0148")]),
    ]
)


def test_key_value_rows_and_inline_labels() -> None:
    draft = extract_referral([INLINE])
    p = draft.patient
    assert (p.given_name.value, p.family_name.value) == ("Eliseo", "Nader")
    assert p.birth_date.value == "1974-03-25"
    assert p.sex.value == "male"
    assert p.phone.value == "(781) 555-0109"
    assert (p.address.city.value, p.address.state.value, p.address.postal_code.value) == (
        "Revere",
        "MA",
        "02151",
    )
    # "Primary payer:" has a colon: its value is on its line or nowhere, never the heading below.
    assert draft.coverage.payer_name.value is None
    assert [c.value for c in draft.referral.reason_icd10] == ["M17.11"]
    assert draft.referrer.phone.value == "(508) 555-0148"


LETTER = page(
    [
        (0.05, [(0.07, "BAYSIDE PRIMARY CARE")]),
        (0.07, [(0.07, "Phone (774) 555-0108 | Fax (978) 555-0147")]),
        (0.15, [(0.07, "RE:"), (0.17, "O'Reilly, Bettina")]),
        (0.17, [(0.07, "DOB:"), (0.17, "Jul 28, 1996")]),
        (0.23, [(0.07, "I am referring Bettina O'Reilly to your Cardiology service for consult.")]),
        (0.25, [(0.07, "Reason for referral: Chest pain on exertion (ICD-10 R07.9).")]),
        (0.27, [(0.07, "The patient can be reached at (351) 555-0188.")]),
        (0.29, [(0.07, "Home address: 575 Blick Ville, Westwood, MA 02217.")]),
        (0.31, [(0.07, "Insurance: Humana, member ID H33412328, group 10350-518.")]),
        (0.40, [(0.07, "Sincerely,")]),
        (0.43, [(0.07, "Quentin Iwasaki, DO")]),
        (0.45, [(0.07, "NPI 1510799111")]),
        (0.47, [(0.07, "Bayside Primary Care")]),
    ]
)


def test_referral_letter_sentences() -> None:
    draft = extract_referral([LETTER])
    p, c, r, ref = draft.patient, draft.coverage, draft.referrer, draft.referral
    assert (p.given_name.value, p.family_name.value) == ("Bettina", "O'Reilly")
    assert p.birth_date.value == "1996-07-28"
    assert p.phone.value == "(351) 555-0188"
    assert p.address.line.value == "575 Blick Ville"
    assert (p.address.city.value, p.address.postal_code.value) == ("Westwood", "02217")
    assert (c.payer_name.value, c.member_id.value, c.group_number.value) == (
        "Humana",
        "H33412328",
        "10350-518",
    )
    assert r.npi.value == "1510799111"
    assert (r.phone.value, r.fax.value) == ("(774) 555-0108", "(978) 555-0147")
    assert ref.specialty.value == "Cardiology"
    assert ref.reason_text.value == "Chest pain on exertion"
    assert [code.value for code in ref.reason_icd10] == ["R07.9"]


def test_patient_phone_is_never_the_practice_number() -> None:
    letterhead_only = page(
        [
            (0.05, [(0.07, "Phone (774) 555-0108 | Fax (978) 555-0147")]),
            (0.15, [(0.07, "DOB:"), (0.17, "07/28/1996")]),
            (0.40, [(0.07, "NPI:"), (0.17, "1510799111")]),
        ]
    )
    draft = extract_referral([letterhead_only])
    assert draft.patient.phone.value is None
    assert draft.referrer.phone.value == "(774) 555-0108"


def test_checkbox_marks_select_the_option() -> None:
    form = page(
        [
            (0.08, [(0.07, "SPECIALTY REFERRAL REQUEST")]),
            (0.12, [(0.07, "Urgency x] Routine Urgent STAT")]),
            (0.30, [(0.07, "Specialty requested (check one)")]),
            (0.32, [(0.07, "Cardiology Dermatology x] Otolaryngology Pulmonology")]),
        ]
    )
    draft = extract_referral([form])
    assert draft.referral.priority.value == "routine"
    assert draft.referral.specialty.value == "Otolaryngology"


def test_lone_birth_date_when_the_label_was_lost() -> None:
    form = page(
        [
            (0.10, [(0.07, "Order date: 2026-12-01")]),
            (0.18, [(0.29, "Lakesha Koepp")]),
            (0.20, [(0.29, "2013-08-13")]),
            (0.30, [(0.07, "Signed 12/01/2026")]),
        ]
    )
    birth = extract_referral([form]).patient.birth_date
    assert birth.value == "2013-08-13"
    assert birth.confidence < 0.5


def test_ambiguous_dates_are_left_empty() -> None:
    form = page([(0.10, [(0.07, "2026-12-01")]), (0.20, [(0.07, "1980-01-01 1990-02-02")])])
    assert extract_referral([form]).patient.birth_date.value is None


def test_empty_page_gives_an_empty_draft() -> None:
    draft = extract_referral([OCRPage(page=1, words=[], engine="t", engine_version="5")])
    assert draft.patient.given_name.value is None
    assert draft.referral.reason_icd10 == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("03/27/1987", dt.date(1987, 3, 27)),
        ("1987-03-27", dt.date(1987, 3, 27)),
        ("Mar 27, 1987", dt.date(1987, 3, 27)),
        ("Jul 28,1996", dt.date(1996, 7, 28)),
        ("O3/27/1987", dt.date(1987, 3, 27)),
        ("13/45/1987", None),
        ("unknown", None),
    ],
)
def test_parse_date(text: str, expected: dt.date | None) -> None:
    assert parse_date(text) == expected


def test_small_parsers() -> None:
    assert parse_sex("F") == "female"
    assert parse_sex("Male") == "male"
    assert parse_sex("Maybe later") is None
    assert parse_icd("M25,511, I1O") == ["M25.511", "I10"]
    assert parse_npi("NPI 1665876037") == "1665876037"
    assert split_name("Swift, Kayleen") == ("Kayleen", "Swift")
    assert split_name("Kayleen Ann Swift") == ("Kayleen", "Swift")
    assert is_rule_artifact("eeee")
    assert is_rule_artifact("-----")
    assert not is_rule_artifact("Lee")
    assert not is_rule_artifact("1000")


def _text_page(number: int, text: str) -> OCRPage:
    return page([(0.1, [(0.07, text)])], number=number)


def test_classification_and_packet_split() -> None:
    pages = [
        _text_page(1, "FAX To: Riverbend Pages: 3 (including cover) CONFIDENTIALITY NOTICE:"),
        _text_page(2, "Referral Form PATIENT NAME DOB NPI ICD-10 Specialty"),
        _text_page(3, "Progress Note Chief complaint Vitals Medications:"),
        _text_page(4, "OUTPATIENT REFERRAL FORM DATE OF BIRTH NPI ICD-10 Specialty"),
        _text_page(5, "To be removed from our fax list, call. Offer for medical offices only."),
        _text_page(6, "Nothing recognizable here"),
    ]
    labels = classify_pages(pages)
    kinds = [p.doc_type for p in labels.pages]
    assert kinds == [
        DocType.COVER_SHEET,
        DocType.REFERRAL_FORM,
        DocType.CLINICAL_NOTES,
        DocType.REFERRAL_FORM,
        DocType.JUNK,
        DocType.OTHER,
    ]
    assert labels.pages[5].confidence < 0.5
    segments, _ = split_packet(labels.pages)
    referrals = [s.pages for s in segments if s.kind is DocType.REFERRAL_FORM]
    assert referrals == [(2, 3), (4,)]
