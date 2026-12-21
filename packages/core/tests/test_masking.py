"""SSNs never leave the OCR step. All numbers are invented (000 and 9xx are never issued)."""

from __future__ import annotations

import pytest

from faxfhir_core.masking import is_masked, mask_ssn
from faxfhir_core.providers import OCRWord


def read(text: str) -> str:
    words = [OCRWord(t, 0.9, (0.1, 0.1, 0.2, 0.2)) for t in text.split(" ")]
    return " ".join(w.text for w in mask_ssn(words))


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("ID 900-45-6789 end", "ID *** end"),
        ("SSN:900-45-6789,", "SSN:***,"),
        ("SSN 900456789 DOB", "SSN *** DOB"),
        ("SSN:900456789", "SSN:***"),
        ("SSN: 900 45 6789 DOB", "SSN: *** *** *** DOB"),
        ("SSN: 900 - 45 - 6789 x", "SSN: *** *** *** *** *** x"),
        ("Social Security No. 900456789", "Social Security No. ***"),
        ("Social Security Number: 900456789", "Social Security Number: ***"),
        ("S.S.N. 9OO45678l", "S.S.N. ***"),  # look-alikes as OCR reads them
        ("SSN xxx-xx-6789", "SSN ***"),
        ("SSN (last 4)", "SSN (last 4)"),
        ("SSN# 6789 Sex", "SSN# *** Sex"),
    ],
)
def test_ssns_are_masked(text: str, masked: str) -> None:
    assert read(text) == masked


@pytest.mark.parametrize(
    "text",
    [
        "Member ID 613906048 Group 80769-678",  # nine digits without a label
        "NPI 1234567893 Phone (617) 555-0142",
        "DOB 1961-03-14 or 03/14/1961",
        "Fax 508-555-0152 ZIP 02151-4321",
        "SSN: DOB 03/14/1961",  # left blank on the form
        "SSN Medicare 1EG4TE5MK73",
        "Social history: 3 drinks",
    ],
)
def test_other_numbers_are_untouched(text: str) -> None:
    assert read(text) == text


def test_masking_twice_changes_nothing_and_keeps_the_place() -> None:
    words = [OCRWord("SSN:", 0.9, (0, 0, 0.1, 0.1)), OCRWord("900456789", 0.8, (0.2, 0, 0.3, 0.1))]
    once = mask_ssn(words)
    assert mask_ssn(once) == once
    assert is_masked(once[1])
    assert (once[1].bbox, once[1].confidence) == (words[1].bbox, 0.8)
