import datetime as dt
from typing import Any

import pytest

from faxfhir_core.matching import MatchDecision, PatientFacts, match_patient
from faxfhir_core.patient_search import (
    SEARCH_PAGE_SIZE,
    candidate_queries,
    candidates_from_resources,
    facts_from_extraction,
    is_searchable,
    merge_search_pages,
    swapped_day_month,
)
from faxfhir_core.schemas import ExtractionResult

DOB = dt.date(1961, 4, 2)


def extraction(**patient: object) -> ExtractionResult:
    def v(value: object) -> dict[str, object]:
        box = {"x0": 0.1, "y0": 0.1, "x1": 0.2, "y1": 0.2}
        return {"value": value, "evidence": {"page": 1, "bbox": box, "raw_text": str(value)}}

    return ExtractionResult.model_validate(
        {
            "patient": {
                "given_name": v(patient.get("given", "Aurelia")),
                "family_name": v(patient.get("family", "Quillfeather")),
                "birth_date": v(patient.get("dob", DOB.isoformat())),
                "sex": v(patient.get("sex", "female")),
                "phone": v(patient.get("phone", "(617) 555-0142")),
                "address": {"postal_code": v(patient.get("zip", "01103-2201"))},
            },
            "coverage": {"member_id": v(patient.get("member", "w123 456-789"))},
        }
    )


def patient_resource(fhir_id: str, **changes: Any) -> dict[str, Any]:
    resource: dict[str, Any] = {
        "resourceType": "Patient",
        "id": fhir_id,
        "name": [{"use": "official", "given": ["Aurelia"], "family": "Quillfeather"}],
        "birthDate": DOB.isoformat(),
        "gender": "female",
        "telecom": [{"system": "phone", "value": "617-555-0142"}],
        "address": [{"postalCode": "01103"}],
    }
    resource.update(changes)
    return resource


def coverage(patient_id: str, member: str) -> dict[str, Any]:
    return {
        "resourceType": "Coverage",
        "id": f"cov-{patient_id}-{member}",
        "beneficiary": {"reference": f"Patient/{patient_id}"},
        "subscriberId": member,
    }


def test_facts_from_extraction_normalizes_like_the_validators() -> None:
    facts = facts_from_extraction(extraction())
    assert facts == PatientFacts(
        given_name="Aurelia",
        family_name="Quillfeather",
        birth_date=DOB,
        sex="female",
        phone_e164="+16175550142",
        postal_code="01103-2201",
        member_id="W123456789",
    )


def test_facts_from_empty_extraction_are_not_searchable() -> None:
    facts = facts_from_extraction(ExtractionResult())
    assert facts == PatientFacts()
    assert not is_searchable(facts)
    assert candidate_queries(facts) == []


def test_invalid_phone_is_dropped_not_guessed() -> None:
    assert facts_from_extraction(extraction(phone="12")).phone_e164 is None


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (dt.date(1961, 4, 2), dt.date(1961, 2, 4)),
        (dt.date(1961, 4, 13), None),  # day 13 cannot be a month
        (dt.date(1961, 4, 4), None),  # unchanged
    ],
)
def test_swapped_day_month(day: dt.date, expected: dt.date | None) -> None:
    assert swapped_day_month(day) == expected


def test_queries_cover_every_blocking_key() -> None:
    queries = candidate_queries(facts_from_extraction(extraction()))
    keys = [{k: v for k, v in q.items() if not k.startswith("_")} for q in queries]
    assert keys == [
        {"birthdate": "1961-04-02"},
        {"birthdate": "1961-02-04"},
        {"family": "Qui", "given": "A"},
        {"family": "Aur", "given": "Q"},
    ]
    for q in queries:
        assert q["_count"] == str(SEARCH_PAGE_SIZE)
        assert q["_revinclude"] == "Coverage:beneficiary"


def test_short_or_punctuated_names_fall_back_to_birth_date() -> None:
    facts = PatientFacts(given_name="Al", family_name="O'Ng", birth_date=DOB)
    queries = candidate_queries(facts)
    assert [q.get("birthdate") for q in queries] == ["1961-04-02", "1961-02-04"]
    assert is_searchable(PatientFacts(family_name="Quillfeather"))


def test_candidates_are_deduplicated_and_inactive_records_skipped() -> None:
    resources = [
        patient_resource("p1"),
        patient_resource("p1"),
        patient_resource("p2", active=False),
        {"resourceType": "OperationOutcome"},
    ]
    found = candidates_from_resources(resources, query_member_id=None)
    assert [c.fhir_id for c in found] == ["p1"]
    facts = found[0].facts
    assert (facts.phone_e164, facts.postal_code, facts.birth_date) == ("+16175550142", "01103", DOB)


def test_partial_birth_date_and_missing_name_do_not_crash() -> None:
    found = candidates_from_resources(
        [patient_resource("p1", birthDate="1961", name=[])], query_member_id=None
    )
    assert found[0].facts.birth_date is None
    assert found[0].facts.family_name is None


def test_member_id_prefers_the_coverage_that_matches_the_query() -> None:
    resources = [
        patient_resource("p1"),
        coverage("p1", "A000"),
        coverage("p1", "W123-456-789"),
    ]
    found = candidates_from_resources(resources, query_member_id="W123456789")
    assert found[0].facts.member_id == "W123456789"
    other = candidates_from_resources(resources, query_member_id="ZZZ")
    assert other[0].facts.member_id == "A000"


def test_any_phone_of_the_chart_can_match() -> None:
    phones = ["617-555-0142", "not a number", "(413) 555-0199"]
    chart = patient_resource("p1", telecom=[{"system": "phone", "value": p} for p in phones])
    for query, compared in (
        ("+14135550199", "+14135550199"),  # the second number
        ("+12125550100", "+16175550142"),  # a number the chart does not have: a mismatch
        (None, "+16175550142"),
    ):
        found = candidates_from_resources([chart], query_member_id=None, query_phone=query)
        assert found[0].facts.phone_e164 == compared


def test_merge_flags_a_full_page_as_truncated() -> None:
    full = [patient_resource(f"p{i}") for i in range(SEARCH_PAGE_SIZE)]
    outcome = merge_search_pages([full, [patient_resource("p0")]], query_member_id=None)
    assert outcome.truncated
    assert outcome.queries == 2
    assert len(outcome.candidates) == SEARCH_PAGE_SIZE


def test_end_to_end_exact_record_is_existing() -> None:
    query = facts_from_extraction(extraction())
    outcome = merge_search_pages(
        [[patient_resource("p1"), coverage("p1", "W123456789")]],
        query_member_id=query.member_id,
    )
    result = match_patient(query, outcome.candidates)
    assert result.decision is MatchDecision.EXISTING
    assert result.best is not None
    assert result.best.fhir_id == "p1"
