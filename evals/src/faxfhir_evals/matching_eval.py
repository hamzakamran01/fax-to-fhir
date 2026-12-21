"""Patient-matching evaluation (PRD target: precision >= 98% at the chosen threshold).

The "EHR" is a set of synthetic patients. Queries imitate what extraction
produces from a fax:

* **positives**: an EHR patient with realistic noise (OCR character errors,
  given and family swapped, day and month transposed, a misread or missing member id,
  missing phone);
* **negatives**: people who are *not* in the EHR but look alike (a relative with
  the same family name and address, a namesake with another birth date, a
  near-identical name typo with another birth date, a twin on the same family plan).

Precision is about ``existing`` decisions: of the documents the matcher linked
to an EHR patient, how many were linked to the right one. ``possible_duplicate``
goes to a human and counts as neither a hit nor an error, and is reported as the
review rate.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import random
import string
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from faxfhir_core.matching import (
    Candidate,
    MatchDecision,
    PatientFacts,
    Thresholds,
    match_patient,
    normalize_name,
)

OCR_CONFUSIONS = {
    "a": "o",
    "o": "a",
    "e": "c",
    "c": "e",
    "l": "1",
    "i": "l",
    "m": "rn",
    "n": "h",
    "u": "v",
    "h": "b",
    "r": "n",
}


def ocr_typo(rng: random.Random, text: str) -> str:
    """One plausible OCR character error (substitution or a dropped letter)."""
    positions = [i for i, ch in enumerate(text.lower()) if ch in OCR_CONFUSIONS]
    if not positions or len(text) < 4:
        return text
    i = rng.choice(positions)
    if rng.random() < 0.2:
        return text[:i] + text[i + 1 :]
    replacement = OCR_CONFUSIONS[text[i].lower()]
    if text[i].isupper():
        replacement = replacement.upper()
    return text[:i] + replacement + text[i + 1 :]


def misread_id(rng: random.Random, member_id: str) -> str:
    """One character of a member id replaced by another of the same kind."""
    i = rng.randrange(len(member_id))
    pool = string.digits if member_id[i].isdigit() else string.ascii_uppercase
    return member_id[:i] + rng.choice(pool.replace(member_id[i], "")) + member_id[i + 1 :]


def _swap_day_month(day: dt.date) -> dt.date:
    if day.day > 12 or day.day == day.month:
        return day.replace(year=day.year + 1)  # not swappable: one field off instead
    return day.replace(month=day.day, day=day.month)


def noisy_copy(rng: random.Random, facts: PatientFacts) -> PatientFacts:
    """A positive query: the same person as read from a degraded fax."""
    changes: dict[str, object] = {}
    roll = rng.random()
    if roll < 0.35:
        changes["family_name"] = ocr_typo(rng, facts.family_name or "")
    elif roll < 0.55:
        changes["given_name"] = ocr_typo(rng, facts.given_name or "")
    elif roll < 0.62:
        changes["given_name"], changes["family_name"] = facts.family_name, facts.given_name
    if facts.birth_date and rng.random() < 0.08:
        changes["birth_date"] = _swap_day_month(facts.birth_date)
    for name in ("phone_e164", "member_id", "postal_code", "sex"):
        if rng.random() < 0.4:
            changes[name] = None
    if facts.member_id and "member_id" not in changes and rng.random() < 0.2:
        changes["member_id"] = misread_id(rng, facts.member_id)
    return dataclasses.replace(facts, **changes)  # type: ignore[arg-type]


def twin(rng: random.Random, facts: PatientFacts, others: Sequence[PatientFacts]) -> PatientFacts:
    """The hardest negative query: same birth date, address, phone and family plan, with a
    member id one character away. Only the given name tells the two people apart."""
    names = sorted({p.given_name for p in others if p.given_name} - {facts.given_name})
    return dataclasses.replace(
        facts,
        given_name=rng.choice(names),
        member_id=misread_id(rng, facts.member_id) if facts.member_id else None,
    )


def lookalike(
    rng: random.Random, facts: PatientFacts, others: Sequence[PatientFacts]
) -> PatientFacts:
    """A negative query: someone else who resembles an EHR patient."""
    assert facts.birth_date is not None  # noqa: S101  (generated patients always have one)
    kind = rng.randrange(3)
    other_dob = facts.birth_date.replace(year=facts.birth_date.year - rng.randint(20, 40))
    if kind == 0:  # relative: same family name and address, other person
        donor = rng.choice(others)
        return PatientFacts(
            given_name=donor.given_name,
            family_name=facts.family_name,
            birth_date=other_dob,
            sex=donor.sex,
            phone_e164=facts.phone_e164,
            postal_code=facts.postal_code,
        )
    if kind == 1:  # namesake born another year
        return PatientFacts(
            given_name=facts.given_name, family_name=facts.family_name, birth_date=other_dob
        )
    return PatientFacts(  # typo-level name, unrelated birth date
        given_name=ocr_typo(rng, facts.given_name or ""),
        family_name=facts.family_name,
        birth_date=dt.date(rng.randint(1940, 2015), rng.randint(1, 12), rng.randint(1, 28)),
    )


@dataclass(frozen=True, slots=True)
class MatchMetrics:
    queries: int
    positives: int
    existing_decisions: int
    correct_existing: int
    wrong_existing: int
    review: int
    precision: float
    recall: float
    review_rate: float


def blocking_candidates(query: PatientFacts, ehr: Sequence[Candidate]) -> list[Candidate]:
    """Cheap candidate search, like a FHIR search would do: shared name prefix or birth date."""
    q_family = normalize_name(query.family_name or "")[:3]
    q_given = normalize_name(query.given_name or "")[:3]
    keys = {q_family, q_given} - {""}
    found = []
    for candidate in ehr:
        c_names = {
            normalize_name(candidate.facts.family_name or "")[:3],
            normalize_name(candidate.facts.given_name or "")[:3],
        }
        if keys & c_names or (query.birth_date and query.birth_date == candidate.facts.birth_date):
            found.append(candidate)
    return found


def evaluate(
    people: Sequence[PatientFacts],
    *,
    seed: int,
    thresholds: Thresholds | None = None,
    negatives_per_positive: float = 1.0,
    twins_per_positive: float = 0.2,
) -> MatchMetrics:
    rng = random.Random(seed)
    ehr = [Candidate(fhir_id=f"Patient/{i}", facts=p) for i, p in enumerate(people)]
    queries: list[tuple[PatientFacts, str | None]] = [
        (noisy_copy(rng, c.facts), c.fhir_id) for c in ehr
    ]
    negatives = round(len(ehr) * negatives_per_positive)
    for _ in range(negatives):
        target = rng.choice(ehr)
        queries.append((lookalike(rng, target.facts, people), None))
    for _ in range(round(len(ehr) * twins_per_positive)):
        queries.append((twin(rng, rng.choice(ehr).facts, people), None))

    existing = correct = wrong = review = 0
    for query, truth in queries:
        result = match_patient(query, blocking_candidates(query, ehr), thresholds)
        if result.decision is MatchDecision.EXISTING:
            existing += 1
            assert result.best is not None  # noqa: S101
            if result.best.fhir_id == truth:
                correct += 1
            else:
                wrong += 1
        elif result.decision is MatchDecision.POSSIBLE_DUPLICATE:
            review += 1
    positives = len(ehr)
    return MatchMetrics(
        queries=len(queries),
        positives=positives,
        existing_decisions=existing,
        correct_existing=correct,
        wrong_existing=wrong,
        review=review,
        precision=round(correct / existing, 4) if existing else 1.0,
        recall=round(correct / positives, 4) if positives else 0.0,
        review_rate=round(review / len(queries), 4) if queries else 0.0,
    )


def people_from_cases(path: Path) -> list[PatientFacts]:
    """One :class:`PatientFacts` per distinct Synthea patient in a ``cases.jsonl`` file."""
    from faxfhir_core.validators.fields import check_us_phone
    from faxfhir_evals.generator.cases import read_cases

    people: dict[str, PatientFacts] = {}
    for case in read_cases(path):
        key = case.synthea_patient_id or case.case_id
        if key in people:
            continue
        patient = case.patient
        people[key] = PatientFacts(
            given_name=patient.given_name,
            family_name=patient.family_name,
            birth_date=patient.birth_date,
            sex=patient.sex.value if patient.sex else None,
            phone_e164=check_us_phone(patient.phone).normalized,
            postal_code=patient.postal_code,
            member_id=case.coverage.member_id,
        )
    return list(people.values())
