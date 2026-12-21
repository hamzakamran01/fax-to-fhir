from __future__ import annotations

import datetime as dt

import pytest

from faxfhir_core.matching import MatchDecision, PatientFacts, match_patient
from faxfhir_core.patient_search import candidate_queries, merge_search_pages
from faxfhir_evals.ehr import (
    LOOKALIKES_PER_PATIENT,
    InMemoryEHR,
    build_ehr,
    facts_from_case,
    is_withheld,
)
from faxfhir_evals.gate import compare, read_baseline, write_baseline

from .sample_cases import INSURED, UNINSURED


def cases(n: int) -> list:  # type: ignore[type-arg]
    return [
        INSURED.model_copy(update={"case_id": f"c{i}", "synthea_patient_id": f"p{i}"})
        for i in range(n)
    ]


def test_withheld_share_is_stable_and_about_a_fifth() -> None:
    ids = [f"p{i}" for i in range(1000)]
    share = sum(is_withheld(i) for i in ids) / len(ids)
    assert 0.15 < share < 0.25
    assert [is_withheld(i) for i in ids[:50]] == [is_withheld(i) for i in ids[:50]]


def test_ehr_holds_known_patients_coverages_and_lookalikes() -> None:
    ehr = build_ehr(cases(30))
    patients = [r for r in ehr.resources if r["resourceType"] == "Patient"]
    coverages = [r for r in ehr.resources if r["resourceType"] == "Coverage"]
    assert len(ehr.known_patient_ids) == sum(not is_withheld(f"p{i}") for i in range(30))
    assert len(coverages) == len(ehr.known_patient_ids)
    assert len(patients) == len(ehr.known_patient_ids) + 30 * LOOKALIKES_PER_PATIENT
    assert build_ehr(cases(30)) == ehr  # deterministic


def test_the_chart_holds_what_every_referral_of_a_patient_says() -> None:
    known = next(c for c in cases(40) if not is_withheld(c.synthea_patient_id or ""))
    moved = known.model_copy(
        update={
            "case_id": "later",
            "patient": known.patient.model_copy(update={"phone": "413-555-0199"}),
            "coverage": known.coverage.model_copy(update={"member_id": "NEW123456"}),
        }
    )
    ehr = InMemoryEHR(build_ehr([known, moved]))
    for case in (known, moved):
        facts = facts_from_case(case)
        pages = [ehr.search("Patient", q) for q in candidate_queries(facts)]
        found = merge_search_pages(
            pages, query_member_id=facts.member_id, query_phone=facts.phone_e164
        )
        matched = match_patient(facts, found.candidates)
        assert matched.decision is MatchDecision.EXISTING
        chart = next(c for c in found.candidates if c.fhir_id == known.synthea_patient_id)
        assert chart.facts.phone_e164 == facts.phone_e164
        assert chart.facts.member_id == facts.member_id


def test_uninsured_patient_has_no_coverage() -> None:
    case = UNINSURED.model_copy(update={"synthea_patient_id": "p-x"})
    ehr = build_ehr([case])
    assert not [r for r in ehr.resources if r["resourceType"] == "Coverage"]


def test_search_follows_medplum_semantics() -> None:
    known = next(c for c in cases(40) if not is_withheld(c.synthea_patient_id or ""))
    ehr = InMemoryEHR(build_ehr([known]))
    facts = facts_from_case(known)
    found_ids = {
        r["id"]
        for q in candidate_queries(facts)
        for r in ehr.search("Patient", q)
        if r["resourceType"] == "Patient"
    }
    assert known.synthea_patient_id in found_ids
    assert ehr.queries == len(candidate_queries(facts))

    by_prefix = ehr.search("Patient", {"family": "quil", "given": "a"})
    assert any(r["id"] == known.synthea_patient_id for r in by_prefix)
    with_cov = ehr.search(
        "Patient",
        {"birthdate": dt.date(1961, 4, 2).isoformat(), "_revinclude": "Coverage:beneficiary"},
    )
    assert any(r["resourceType"] == "Coverage" for r in with_cov)
    assert ehr.search("Patient", {"birthdate": "1900-01-01"}) == []
    assert len(ehr.search("Patient", {"family": "Qui", "_count": "1"})) == 1
    with pytest.raises(ValueError, match="Patient"):
        ehr.search("Coverage", {})


def test_facts_from_case_normalizes_phone_and_zip() -> None:
    facts = facts_from_case(INSURED)
    assert facts == PatientFacts(
        given_name="Aurelia",
        family_name="Quillfeather",
        birth_date=dt.date(1961, 4, 2),
        sex="female",
        phone_e164="+14135550142",
        postal_code="01103",
        member_id="XQZ123456789",
    )


# --------------------------------------------------------------------------- gate


def test_gate_flags_drops_and_rises_by_direction() -> None:
    base = {"critical_field_accuracy": 0.9, "silent_critical_errors": 2.0, "match_recall": None}
    same = compare(base, dict(base))
    assert same.passed

    worse = compare(base, {**base, "critical_field_accuracy": 0.89})
    assert [d.metric for d in worse.regressions] == ["critical_field_accuracy"]
    more_silent = compare(base, {**base, "silent_critical_errors": 3.0})
    assert not more_silent.passed
    better = compare(base, {**base, "critical_field_accuracy": 0.95, "silent_critical_errors": 0.0})
    assert better.passed

    tolerant = compare(base, {**base, "critical_field_accuracy": 0.885}, tolerance=0.02)
    assert tolerant.passed
    vanished = compare({"split_accuracy": 1.0}, {"split_accuracy": None})
    assert not vanished.passed
    new_metric = compare({}, {"split_accuracy": 0.5})
    assert new_metric.passed
    assert any("REGRESSED" in line for line in worse.summary_lines())


def test_baseline_round_trip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "b" / "smoke.json"
    assert read_baseline(path) is None
    write_baseline(path, split="smoke", headline={"x": 0.5}, run_info={"mode": "replay"})
    stored = read_baseline(path)
    assert stored is not None
    assert stored["headline"] == {"x": 0.5}
    path.write_text('{"format": "0"}', encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        read_baseline(path)
