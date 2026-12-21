"""Payer alias table and normalization (PRD F5, payer normalization).

Faxes name payers loosely ("BCBS", "Blue Cross", "United Healthcare Community
Plan"). Normalization maps such text to one canonical payer id, which becomes the
FHIR Organization's business identifier (docs/DATA_MODEL.md). Matching is exact
on a normalized form (lowercase, punctuation removed, spaces collapsed): a fuzzy
guess here would silently attach the wrong insurer, so unknown text stays
unmatched and goes to a human.

These are public payer names used only as reference data. Member ids attached to
them anywhere in this project are synthetic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class Payer:
    id: str
    """Stable id, ``payer:<slug>``. Used as the Organization identifier value."""
    name: str
    aliases: tuple[str, ...]
    member_id_pattern: str
    """Shape of a member id for this payer, used by validators and the generator:
    ``A`` letter, ``9`` digit, anything else literal."""


PAYERS: tuple[Payer, ...] = (
    Payer(
        "payer:medicare", "Medicare", ("medicare", "cms medicare", "medicare part b"), "9AA9AA9AA99"
    ),
    Payer(
        "payer:medicaid", "Medicaid", ("medicaid", "masshealth", "state medicaid"), "999999999999"
    ),
    Payer(
        "payer:dual-eligible",
        "Dual Eligible",
        ("dual eligible", "medicare medicaid dual", "dual"),
        "9AA9AA9AA99",
    ),
    Payer("payer:humana", "Humana", ("humana", "humana inc", "humana medicare"), "H99999999"),
    Payer(
        "payer:bcbs",
        "Blue Cross Blue Shield",
        ("blue cross blue shield", "bcbs", "blue cross", "bluecross blueshield", "bcbsma"),
        "AAA999999999",
    ),
    Payer(
        "payer:uhc",
        "UnitedHealthcare",
        ("unitedhealthcare", "united healthcare", "uhc", "united health care", "unitedhealth"),
        "999999999",
    ),
    Payer("payer:aetna", "Aetna", ("aetna", "aetna health", "aetna inc"), "W999999999"),
    Payer(
        "payer:cigna", "Cigna Health", ("cigna", "cigna health", "cigna healthcare"), "U99999999"
    ),
    Payer("payer:anthem", "Anthem", ("anthem", "anthem bcbs", "anthem blue cross"), "AAA999A99999"),
)

_NON_WORD = re.compile(r"[^a-z0-9]+")
_SPACING = re.compile(r"[\s-]")


def normalize_text(text: str) -> str:
    """Lowercase, replace punctuation with spaces, collapse whitespace."""
    return " ".join(_NON_WORD.sub(" ", text.lower()).split())


_BY_ALIAS: MappingProxyType[str, Payer] = MappingProxyType(
    {normalize_text(alias): payer for payer in PAYERS for alias in (payer.name, *payer.aliases)}
)
_BY_ID: MappingProxyType[str, Payer] = MappingProxyType({p.id: p for p in PAYERS})


def normalize_payer(text: str) -> Payer | None:
    """Return the payer whose alias exactly matches ``text`` after normalization."""
    return _BY_ALIAS.get(normalize_text(text))


def payer_by_id(payer_id: str) -> Payer:
    return _BY_ID[payer_id]


def matches_member_id_pattern(member_id: str, pattern: str) -> bool:
    """True if ``member_id`` has the shape ``pattern`` describes (see :class:`Payer`)."""
    if len(member_id) != len(pattern):
        return False
    for char, rule in zip(member_id, pattern, strict=True):
        if rule == "A":
            if not ("A" <= char <= "Z"):
                return False
        elif rule == "9":
            if not char.isdigit():
                return False
        elif char != rule:
            return False
    return True


_AS_DIGIT = MappingProxyType(
    {"O": "0", "I": "1", "L": "1", "/": "1", "|": "1", "S": "5", "B": "8", "Z": "2"}
)
_AS_LETTER = MappingProxyType({"0": "O", "5": "S", "8": "B", "2": "Z"})
"""``1`` is left out: it may be an ``I`` or an ``L``, and the format cannot say which."""


def repair_member_id(member_id: str, pattern: str) -> str | None:
    """``member_id`` with look-alike characters replaced where ``pattern`` decides them.

    A payer format says which positions hold a digit, so an ``O`` there was a ``0``. Returns
    None when nothing needs repair or when the result still would not fit the format: the
    value then stays as it was read.
    """
    compact = _SPACING.sub("", member_id).upper()
    if len(compact) != len(pattern) or matches_member_id_pattern(compact, pattern):
        return None
    repaired = "".join(
        _AS_DIGIT.get(char, char)
        if rule == "9"
        else _AS_LETTER.get(char, char)
        if rule == "A"
        else char
        for char, rule in zip(compact, pattern, strict=True)
    )
    return repaired if matches_member_id_pattern(repaired, pattern) else None
