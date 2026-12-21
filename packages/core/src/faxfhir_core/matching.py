"""Patient matching (PRD F7): is the fax about a patient the EHR already has?

Outcome per document: ``existing`` (one clear match), ``possible_duplicate``
(close candidates a human must pick from), ``new``, or ``insufficient_data`` when
the fax gives nothing to search on (a human must identify the patient). The bundle builder never
guesses: only ``existing`` references a Patient id, and only after a human
approves (docs/adr/0007).

Scoring is a transparent weighted sum of per-feature similarities, so a
reviewer can see why a candidate scored what it did. Weights and thresholds
favour precision (PRD target: precision >= 98%): a wrong ``existing`` merges two
people's records, while a missed match only costs a reviewer a click. Defaults
are starting values; task 2.7 tunes them on the dev split.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from faxfhir_core.validators.agreement import levenshtein

# --------------------------------------------------------------------------- string similarity


def jaro(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    window = max(max(len(a), len(b)) // 2 - 1, 0)
    a_flags = [False] * len(a)
    b_flags = [False] * len(b)
    matches = 0
    for i, char in enumerate(a):
        low, high = max(0, i - window), min(len(b), i + window + 1)
        for j in range(low, high):
            if not b_flags[j] and b[j] == char:
                a_flags[i] = b_flags[j] = True
                matches += 1
                break
    if matches == 0:
        return 0.0
    a_matched = [c for c, f in zip(a, a_flags, strict=True) if f]
    b_matched = [c for c, f in zip(b, b_flags, strict=True) if f]
    transpositions = sum(x != y for x, y in zip(a_matched, b_matched, strict=True)) / 2
    return (matches / len(a) + matches / len(b) + (matches - transpositions) / matches) / 3


def jaro_winkler(a: str, b: str, *, prefix_scale: float = 0.1) -> float:
    """Jaro similarity boosted by a common prefix of up to 4 characters."""
    score = jaro(a, b)
    prefix = 0
    for x, y in zip(a[:4], b[:4], strict=False):
        if x != y:
            break
        prefix += 1
    return score + prefix * prefix_scale * (1 - score)


_NAME_JUNK = re.compile(r"[^a-z]")


def normalize_name(name: str) -> str:
    """Strip accents, case, spaces and punctuation: ``O'Marlow-Diaz`` -> ``omarlowdiaz``."""
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_only = decomposed.encode("ascii", "ignore").decode()
    return _NAME_JUNK.sub("", ascii_only.lower())


# --------------------------------------------------------------------------- features


@dataclass(frozen=True, slots=True)
class PatientFacts:
    """Comparable facts about a person: from the fax (query) or the EHR (candidate)."""

    given_name: str | None = None
    family_name: str | None = None
    birth_date: dt.date | None = None
    sex: str | None = None
    phone_e164: str | None = None
    postal_code: str | None = None
    member_id: str | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    fhir_id: str
    facts: PatientFacts


def name_similarity(query: PatientFacts, candidate: PatientFacts) -> float:
    """Best of straight and swapped (given <-> family) comparison."""
    qg, qf = normalize_name(query.given_name or ""), normalize_name(query.family_name or "")
    cg, cf = normalize_name(candidate.given_name or ""), normalize_name(candidate.family_name or "")
    if not (qg or qf) or not (cg or cf):
        return 0.0
    straight = 0.45 * jaro_winkler(qg, cg) + 0.55 * jaro_winkler(qf, cf)
    swapped = 0.45 * jaro_winkler(qg, cf) + 0.55 * jaro_winkler(qf, cg)
    # A swap is a real error mode, but a slightly weaker signal than a straight match.
    return max(straight, swapped * 0.95)


def birth_date_similarity(a: dt.date | None, b: dt.date | None) -> float:
    """1 exact; 0.8 day and month swapped; 0.6 one field off; 0 otherwise."""
    if a is None or b is None:
        return 0.0
    if a == b:
        return 1.0
    if a.year == b.year and a.month == b.day and a.day == b.month:
        return 0.8
    same = (a.year == b.year) + (a.month == b.month) + (a.day == b.day)
    if same == 2:
        return 0.6
    return 0.0


def _equal(a: str | None, b: str | None) -> float | None:
    """1 or 0 when both are known, None when either is missing (feature skipped)."""
    if not a or not b:
        return None
    return 1.0 if a.strip().upper() == b.strip().upper() else 0.0


MISREAD_CHARACTERS = 2
"""Member IDs this close count as one ID misread, if name and birth date agree exactly."""


def member_id_similarity(a: str | None, b: str | None, *, same_person: bool) -> float | None:
    """1 when equal, 0 when different, in between for a likely misreading.

    Without ``same_person`` (exact name and birth date) a near ID earns nothing: twins on one
    family plan can have IDs that differ in the last digit.
    """
    equal = _equal(a, b)
    if not a or not b or equal == 1.0 or not same_person:
        return equal
    left, right = a.strip().upper(), b.strip().upper()
    edits = levenshtein(left, right)
    if edits > MISREAD_CHARACTERS:
        return 0.0
    return 1.0 - edits / max(len(left), len(right))


WEIGHTS: dict[str, float] = {
    "name": 0.35,
    "birth_date": 0.35,
    "sex": 0.05,
    "phone": 0.10,
    "postal_code": 0.05,
    "member_id": 0.10,
}


@dataclass(frozen=True, slots=True)
class Score:
    fhir_id: str
    total: float
    features: dict[str, float] = field(default_factory=dict)
    """Per-feature similarity in [0, 1]. Stored as ``features_json`` for the reviewer."""


def score_candidate(query: PatientFacts, candidate: Candidate) -> Score:
    features: dict[str, float] = {
        "name": name_similarity(query, candidate.facts),
        "birth_date": birth_date_similarity(query.birth_date, candidate.facts.birth_date),
    }
    optional = {
        "sex": _equal(query.sex, candidate.facts.sex),
        "phone": _equal(query.phone_e164, candidate.facts.phone_e164),
        "postal_code": _equal(
            (query.postal_code or "")[:5] or None, (candidate.facts.postal_code or "")[:5] or None
        ),
        "member_id": member_id_similarity(
            query.member_id,
            candidate.facts.member_id,
            same_person=features["name"] == 1.0 and features["birth_date"] == 1.0,
        ),
    }
    features.update({k: v for k, v in optional.items() if v is not None})
    # Renormalize over the features actually available, so missing data neither helps
    # nor hurts. Name and birth date are always counted.
    weight_sum = sum(WEIGHTS[k] for k in features)
    total = sum(WEIGHTS[k] * v for k, v in features.items()) / weight_sum
    # A birth date that is simply different is strong evidence of a different person.
    if features["birth_date"] == 0.0:
        total = min(total, 0.6)
    return Score(
        fhir_id=candidate.fhir_id,
        total=round(total, 4),
        features={k: round(v, 4) for k, v in features.items()},
    )


# --------------------------------------------------------------------------- decision


class MatchDecision(StrEnum):
    EXISTING = "existing"
    POSSIBLE_DUPLICATE = "possible_duplicate"
    NEW = "new"
    INSUFFICIENT_DATA = "insufficient_data"
    """Not searched: the fax has neither a birth date nor a usable family name."""


@dataclass(frozen=True, slots=True)
class Thresholds:
    existing: float = 0.92
    """At or above: a confident match."""
    possible: float = 0.75
    """At or above (and below ``existing``): show to a human as a possible duplicate."""
    margin: float = 0.05
    """The best candidate must beat the runner-up by this much to be ``existing``."""


@dataclass(frozen=True, slots=True)
class MatchResult:
    decision: MatchDecision
    best: Score | None
    candidates: tuple[Score, ...]
    """All scored candidates, best first. Persisted in ``patient_matches``."""


def match_patient(
    query: PatientFacts,
    candidates: Sequence[Candidate],
    thresholds: Thresholds | None = None,
) -> MatchResult:
    limits = thresholds or Thresholds()
    scores = sorted(
        (score_candidate(query, c) for c in candidates), key=lambda s: s.total, reverse=True
    )
    if not scores or scores[0].total < limits.possible:
        return MatchResult(MatchDecision.NEW, scores[0] if scores else None, tuple(scores))
    best = scores[0]
    runner_up = scores[1].total if len(scores) > 1 else 0.0
    if best.total >= limits.existing and best.total - runner_up >= limits.margin:
        return MatchResult(MatchDecision.EXISTING, best, tuple(scores))
    return MatchResult(MatchDecision.POSSIBLE_DUPLICATE, best, tuple(scores))
