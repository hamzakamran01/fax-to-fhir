"""NPI check digit (PLAN.md C4).

An NPI is 10 digits; the last is a Luhn check digit computed over the constant
prefix ``80840`` (the ISO card-issuer prefix for US health identifiers) followed
by the first 9 digits. The PRD's "Luhn check" is this, not plain Luhn over the 10
digits. Reference: CMS, "Requirements for NPI check digit".
"""

from __future__ import annotations

NPI_PREFIX = "80840"


def _luhn_check_digit(payload: str) -> int:
    """Check digit that makes ``payload + digit`` pass Luhn."""
    total = 0
    # Walk from the right; the digit next to the (future) check digit is doubled.
    for position, char in enumerate(reversed(payload)):
        digit = int(char)
        if position % 2 == 0:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return (10 - total % 10) % 10


def npi_check_digit(first_nine: str) -> int:
    if len(first_nine) != 9 or not first_nine.isdigit():
        raise ValueError("expected the first 9 digits of an NPI")
    return _luhn_check_digit(NPI_PREFIX + first_nine)


def is_valid_npi(value: str) -> bool:
    """True for a 10-digit string, first digit 1 or 2, with a correct check digit."""
    if len(value) != 10 or not value.isdigit() or value[0] not in "12":
        return False
    return npi_check_digit(value[:9]) == int(value[9])
