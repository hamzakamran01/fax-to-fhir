import pytest

from faxfhir_core.reference.payers import (
    PAYERS,
    matches_member_id_pattern,
    normalize_payer,
    normalize_text,
    payer_by_id,
)
from faxfhir_core.validators.npi import is_valid_npi, npi_check_digit

# CMS worked example: 123456789 -> check digit 3.
CMS_EXAMPLE = "1234567893"


def test_cms_worked_example() -> None:
    assert npi_check_digit("123456789") == 3
    assert is_valid_npi(CMS_EXAMPLE)


@pytest.mark.parametrize(
    "value",
    [
        "1234567890",  # wrong check digit
        "3234567893",  # NPIs start with 1 or 2
        "123456789",  # too short
        "12345678934",  # too long
        "12345678a3",  # not digits
        "",
    ],
)
def test_invalid_npis(value: str) -> None:
    assert not is_valid_npi(value)


def test_every_single_digit_typo_is_caught() -> None:
    for position in range(10):
        for replacement in "0123456789":
            if replacement == CMS_EXAMPLE[position]:
                continue
            typo = CMS_EXAMPLE[:position] + replacement + CMS_EXAMPLE[position + 1 :]
            assert not is_valid_npi(typo), typo


def test_check_digit_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="first 9"):
        npi_check_digit("12345")


@pytest.mark.parametrize(
    ("text", "payer_id"),
    [
        ("BCBS", "payer:bcbs"),
        ("Blue Cross / Blue Shield", "payer:bcbs"),
        ("  united   HEALTHCARE ", "payer:uhc"),
        ("UHC", "payer:uhc"),
        ("Aetna, Inc.", "payer:aetna"),
        ("MassHealth", "payer:medicaid"),
        ("Cigna Health", "payer:cigna"),
    ],
)
def test_aliases_normalize(text: str, payer_id: str) -> None:
    payer = normalize_payer(text)
    assert payer is not None
    assert payer.id == payer_id


@pytest.mark.parametrize("text", ["Blue", "Acme Insurance", "", "Aetnaa"])
def test_unknown_payers_stay_unmatched(text: str) -> None:
    assert normalize_payer(text) is None


def test_aliases_are_unique_across_payers() -> None:
    seen: dict[str, str] = {}
    for payer in PAYERS:
        for alias in (payer.name, *payer.aliases):
            key = normalize_text(alias)
            assert seen.setdefault(key, payer.id) == payer.id, key


def test_member_id_patterns() -> None:
    assert matches_member_id_pattern("W123456789", payer_by_id("payer:aetna").member_id_pattern)
    assert not matches_member_id_pattern("X123456789", "W999999999")
    assert not matches_member_id_pattern("W12345678", "W999999999")
    assert matches_member_id_pattern("ABC123456789", "AAA999999999")
    assert not matches_member_id_pattern("abc123456789", "AAA999999999")
