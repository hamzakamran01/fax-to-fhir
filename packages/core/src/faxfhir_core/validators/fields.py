"""Field validators: birth date and age, US phone, ZIP and state, ICD-10-CM, member id.

All pure. Each returns a :class:`~faxfhir_core.validators.base.Check`.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Collection

from faxfhir_core.reference.payers import Payer, matches_member_id_pattern
from faxfhir_core.validators.base import Check, Status, missing, ok
from faxfhir_core.validators.npi import is_valid_npi

MAX_AGE_YEARS = 120
OLD_AGE_WARNING_YEARS = 105

# --------------------------------------------------------------------------- dates


def age_on(birth_date: dt.date, day: dt.date) -> int:
    years = day.year - birth_date.year
    return years - ((day.month, day.day) < (birth_date.month, birth_date.day))


def check_birth_date(value: dt.date | None, *, today: dt.date) -> Check:
    if value is None:
        return missing()
    if value > today:
        return Check(Status.INVALID, "future_date")
    age = age_on(value, today)
    if age > MAX_AGE_YEARS:
        return Check(Status.INVALID, "implausible_age")
    if age >= OLD_AGE_WARNING_YEARS:
        return Check(Status.WARNING, "very_old", value.isoformat())
    return ok(normalized=value.isoformat())


# --------------------------------------------------------------------------- phone

_PHONE_DIGITS = re.compile(r"\d")
_EXTENSION = re.compile(r"\s*(?:x|ext\.?|extension)\s*\d+\s*$", re.IGNORECASE)


def check_us_phone(value: str | None) -> Check:
    """NANP number to E.164 (``+16175550142``). Extensions are dropped."""
    if value is None or not value.strip():
        return missing()
    digits = "".join(_PHONE_DIGITS.findall(_EXTENSION.sub("", value)))
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    if len(digits) != 10:
        return Check(Status.INVALID, "wrong_length")
    area, exchange = digits[:3], digits[3:6]
    if area[0] in "01" or exchange[0] in "01":
        return Check(Status.INVALID, "not_nanp")
    if area[1:] == "11" or exchange[1:] == "11":
        return Check(Status.INVALID, "service_code")
    return ok(normalized=f"+1{digits}")


# --------------------------------------------------------------------------- ZIP and state

US_STATES: frozenset[str] = frozenset(
    [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "DC",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "PR",
        "VI",
        "GU",
        "AS",
        "MP",
    ]
)

# First three ZIP digits per state (USPS prefix ranges, inclusive). Approximate at the
# edges, so a mismatch is a warning, never invalid.
_ZIP3_RANGES: dict[str, tuple[tuple[int, int], ...]] = {
    "MA": ((10, 27), (55, 55)),
    "RI": ((28, 29),),
    "NH": ((30, 38),),
    "ME": ((39, 49),),
    "VT": ((50, 59),),
    "CT": ((60, 69),),
    "NJ": ((70, 89),),
    "NY": ((5, 5), (100, 149)),
    "PR": ((6, 7), (9, 9)),
    "VI": ((8, 8),),
    "PA": ((150, 196),),
    "DE": ((197, 199),),
    "DC": ((200, 205), (569, 569)),
    "MD": ((206, 219),),
    "VA": ((201, 201), (220, 246)),
    "WV": ((247, 268),),
    "NC": ((270, 289),),
    "SC": ((290, 299),),
    "GA": ((300, 319), (398, 399)),
    "FL": ((320, 349),),
    "AL": ((350, 369),),
    "TN": ((370, 385),),
    "MS": ((386, 397),),
    "KY": ((400, 427),),
    "OH": ((430, 459),),
    "IN": ((460, 479),),
    "MI": ((480, 499),),
    "IA": ((500, 528),),
    "WI": ((530, 549),),
    "MN": ((550, 567),),
    "SD": ((570, 577),),
    "ND": ((580, 588),),
    "MT": ((590, 599),),
    "IL": ((600, 629),),
    "MO": ((630, 658),),
    "KS": ((660, 679),),
    "NE": ((680, 693),),
    "LA": ((700, 714),),
    "AR": ((716, 729),),
    "OK": ((730, 749),),
    "TX": ((733, 733), (750, 799), (885, 885)),
    "CO": ((800, 816),),
    "WY": ((820, 831),),
    "ID": ((832, 838),),
    "UT": ((840, 847),),
    "AZ": ((850, 865),),
    "NM": ((870, 884),),
    "NV": ((889, 898),),
    "CA": ((900, 961),),
    "HI": ((967, 968),),
    "GU": ((969, 969),),
    "AS": ((967, 967),),
    "MP": ((969, 969),),
    "OR": ((970, 979),),
    "WA": ((980, 994),),
    "AK": ((995, 999),),
}

_ZIP = re.compile(r"^(\d{5})(?:-?(\d{4}))?$")


def check_state(value: str | None) -> Check:
    if value is None or not value.strip():
        return missing()
    code = value.strip().upper()
    if code not in US_STATES:
        return Check(Status.INVALID, "unknown_state")
    return ok(normalized=code)


def check_zip(value: str | None, *, state: str | None = None) -> Check:
    if value is None or not value.strip():
        return missing()
    match = _ZIP.match(value.strip())
    if match is None:
        return Check(Status.INVALID, "bad_format")
    five, plus4 = match.groups()
    normalized = f"{five}-{plus4}" if plus4 else five
    if five == "00000":
        return Check(Status.INVALID, "placeholder_zip")
    if state is not None:
        ranges = _ZIP3_RANGES.get(state.strip().upper())
        if ranges is not None:
            prefix = int(five[:3])
            if not any(low <= prefix <= high for low, high in ranges):
                return Check(Status.WARNING, "zip_state_mismatch", normalized)
    return ok(normalized=normalized)


# --------------------------------------------------------------------------- ICD-10-CM

# Letter (not U, reserved), digit, alphanumeric, then an optional dot and up to 4 more.
_ICD10CM = re.compile(r"^([A-TV-Z][0-9][0-9A-Z])(?:\.?([0-9A-Z]{1,4}))?$")


def normalize_icd10(value: str) -> str | None:
    """``e119`` or ``E11.9`` -> ``E11.9``; None if the shape is wrong."""
    match = _ICD10CM.match(value.strip().upper())
    if match is None:
        return None
    category, rest = match.groups()
    return f"{category}.{rest}" if rest else category


def check_icd10(value: str | None, *, code_set: Collection[str] | None = None) -> Check:
    """Shape check always; existence check when a code set (dotless, uppercase) is loaded.

    ``code_set`` holds billable codes from the current CDC/NCHS ICD-10-CM release
    (PLAN.md C10). A category such as ``E11`` is not billable and fails there.
    """
    if value is None or not value.strip():
        return missing()
    normalized = normalize_icd10(value)
    if normalized is None:
        return Check(Status.INVALID, "bad_format")
    if code_set is None:
        return Check(Status.NOT_CHECKED, "no_code_set", normalized)
    if normalized.replace(".", "") not in code_set:
        return Check(Status.INVALID, "unknown_code")
    return ok(normalized=normalized)


def load_icd10_order_file(lines: Collection[str]) -> frozenset[str]:
    """Billable codes from the CMS/NCHS ``icd10cm_order_<year>.txt`` fixed-width file.

    Columns: order number (5), blank, code (7), blank, billable flag (1: ``1`` yes).
    """
    codes: set[str] = set()
    for line in lines:
        if len(line) < 16:
            continue
        code = line[6:13].strip()
        if line[14] == "1" and code:
            codes.add(code.upper())
    return frozenset(codes)


# --------------------------------------------------------------------------- identifiers


def check_npi(value: str | None) -> Check:
    if value is None or not value.strip():
        return missing()
    digits = re.sub(r"[\s-]", "", value)
    if not is_valid_npi(digits):
        return Check(Status.INVALID, "bad_check_digit" if digits.isdigit() else "bad_format")
    return ok(normalized=digits)


def _compact_id(text: str) -> str:
    return re.sub(r"[\s-]", "", text).upper()


def check_member_id(value: str | None, payer: Payer | None, *, quote: str | None = None) -> Check:
    """``quote`` is the text on the page. A value that is not in it was repaired from the
    payer's format, which is likely right but must be seen by the reviewer."""
    if value is None or not value.strip():
        return missing()
    compact = _compact_id(value)
    if payer is None:
        return Check(Status.NOT_CHECKED, "unknown_payer", compact)
    if not matches_member_id_pattern(compact, payer.member_id_pattern):
        return Check(Status.WARNING, "unexpected_shape", compact)
    if quote is not None and compact not in _compact_id(quote):
        return Check(Status.WARNING, "repaired_characters", compact)
    return ok(normalized=compact)
