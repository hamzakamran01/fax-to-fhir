import dataclasses
import datetime as dt

import pytest

from faxfhir_core.matching import (
    Candidate,
    MatchDecision,
    PatientFacts,
    Thresholds,
    birth_date_similarity,
    jaro,
    jaro_winkler,
    match_patient,
    name_similarity,
    normalize_name,
    score_candidate,
)

DOB = dt.date(1961, 4, 2)
AURELIA = PatientFacts(
    given_name="Aurelia",
    family_name="Quillfeather",
    birth_date=DOB,
    sex="female",
    phone_e164="+16175550142",
    postal_code="01103",
    member_id="W123456789",
)


def cand(fhir_id: str, **changes: object) -> Candidate:
    values = {
        "given_name": AURELIA.given_name,
        "family_name": AURELIA.family_name,
        "birth_date": AURELIA.birth_date,
        "sex": AURELIA.sex,
        "phone_e164": AURELIA.phone_e164,
        "postal_code": AURELIA.postal_code,
        "member_id": AURELIA.member_id,
    }
    values.update(changes)
    return Candidate(fhir_id=fhir_id, facts=PatientFacts(**values))  # type: ignore[arg-type]


def test_jaro_reference_values() -> None:
    # Classic examples from the record-linkage literature.
    assert jaro("martha", "marhta") == pytest.approx(0.9444, abs=1e-4)
    assert jaro_winkler("martha", "marhta") == pytest.approx(0.9611, abs=1e-4)
    assert jaro_winkler("dixon", "dicksonx") == pytest.approx(0.8133, abs=1e-4)
    assert jaro("", "abc") == 0.0
    assert jaro_winkler("same", "same") == 1.0


def test_name_normalization() -> None:
    assert normalize_name("O'Marlow-Díaz ") == "omarlowdiaz"


def test_swapped_names_still_match() -> None:
    swapped = PatientFacts(given_name="Quillfeather", family_name="Aurelia")
    assert name_similarity(swapped, AURELIA) > 0.9


@pytest.mark.parametrize(
    ("other", "expected"),
    [
        (DOB, 1.0),
        (dt.date(1961, 2, 4), 0.8),  # day and month swapped
        (dt.date(1962, 4, 2), 0.6),  # one field off
        (dt.date(1975, 9, 30), 0.0),
        (None, 0.0),
    ],
)
def test_birth_date_similarity(other: dt.date | None, expected: float) -> None:
    assert birth_date_similarity(DOB, other) == expected


def test_exact_match_is_existing() -> None:
    result = match_patient(AURELIA, [cand("p1"), cand("p2", given_name="Bram", birth_date=None)])
    assert result.decision is MatchDecision.EXISTING
    assert result.best is not None
    assert result.best.fhir_id == "p1"
    assert result.best.total == 1.0


def test_ocr_typo_in_name_is_still_existing() -> None:
    query = PatientFacts(given_name="Aurella", family_name="Quilfeather", birth_date=DOB)
    result = match_patient(query, [cand("p1")])
    assert result.decision is MatchDecision.EXISTING


def test_same_name_different_birth_date_is_never_existing() -> None:
    query = PatientFacts(
        given_name="Aurelia", family_name="Quillfeather", birth_date=dt.date(1990, 1, 1)
    )
    result = match_patient(query, [cand("p1")])
    assert result.decision is MatchDecision.NEW
    assert result.best is not None
    assert result.best.total <= 0.6


def test_two_close_candidates_go_to_a_human() -> None:
    twins = [cand("p1"), cand("p2", phone_e164=None, member_id=None)]
    query = PatientFacts(given_name="Aurelia", family_name="Quillfeather", birth_date=DOB)
    result = match_patient(query, twins)
    assert result.decision is MatchDecision.POSSIBLE_DUPLICATE
    assert len(result.candidates) == 2


def test_partial_evidence_is_possible_duplicate() -> None:
    query = PatientFacts(given_name="Aurelia", family_name="Quillfeather", birth_date=DOB)
    result = match_patient(query, [cand("p1", birth_date=dt.date(1961, 2, 4))])
    assert result.decision is MatchDecision.POSSIBLE_DUPLICATE


def test_no_candidates_is_new() -> None:
    result = match_patient(AURELIA, [])
    assert (result.decision, result.best, result.candidates) == (MatchDecision.NEW, None, ())


def test_missing_optional_features_do_not_penalize() -> None:
    sparse = PatientFacts(given_name="Aurelia", family_name="Quillfeather", birth_date=DOB)
    assert score_candidate(sparse, cand("p1")).total == 1.0
    assert set(score_candidate(sparse, cand("p1")).features) == {"name", "birth_date"}


def test_conflicting_member_id_lowers_score() -> None:
    full = score_candidate(AURELIA, cand("p1")).total
    conflict = score_candidate(AURELIA, cand("p1", member_id="W999999999")).total
    assert conflict < full


def test_thresholds_are_configurable() -> None:
    strict = Thresholds(existing=0.999, possible=0.99, margin=0.0)
    query = PatientFacts(given_name="Aurella", family_name="Quillfeather", birth_date=DOB)
    assert match_patient(query, [cand("p1")], strict).decision is MatchDecision.NEW


@pytest.mark.parametrize(
    ("read", "decision"),
    [
        ("W123456789", MatchDecision.EXISTING),
        ("W123456780", MatchDecision.EXISTING),  # one digit misread
        ("W12345670", MatchDecision.EXISTING),  # one misread, one lost
        ("W987654321", MatchDecision.POSSIBLE_DUPLICATE),  # another ID: a human looks
    ],
)
def test_a_misread_member_id_does_not_hide_a_known_patient(
    read: str, decision: MatchDecision
) -> None:
    query = dataclasses.replace(AURELIA, member_id=read)
    assert match_patient(query, [cand("Patient/1")]).decision is decision


def test_a_twin_with_a_neighbouring_member_id_is_not_the_same_person() -> None:
    twin = dataclasses.replace(AURELIA, given_name="Amelia", member_id="W123456788")
    score = score_candidate(twin, cand("Patient/1"))
    assert score.features["member_id"] == 0.0
    assert match_patient(twin, [cand("Patient/1")]).decision is not MatchDecision.EXISTING
