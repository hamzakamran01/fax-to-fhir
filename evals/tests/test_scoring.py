"""Four-way field outcomes, fuzzy rates, breakdowns, FHIR validity and run comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from faxfhir_core.schemas import DocType
from faxfhir_core.state import DocumentState
from faxfhir_evals.cli import main
from faxfhir_evals.compare_runs import compare_lines
from faxfhir_evals.fhir_validity import outcome_bundle, resource_errors
from faxfhir_evals.metrics import Outcome, compare_field, compute_metrics, similarity
from faxfhir_evals.outcomes import DocumentOutcome, FieldFlag, PageOutcome, SegmentOutcome
from faxfhir_evals.report import render_markdown, write_report

from .sample_cases import INSURED, UNINSURED
from .test_metrics import result_from_case, truth_doc

RUN = {"split": "dev", "mode": "live", "git_sha": "abc", "prompts": ["p/v1"], "label": "m"}


def outcome(profile: str = "fax_fine", **overrides: str | None) -> DocumentOutcome:
    return DocumentOutcome(
        document_id="doc-t-1",
        tier="clean",
        profile=profile,
        pages=(PageOutcome(page_no=1, doc_type=DocType.REFERRAL_FORM, segment_no=1),),
        segments=(
            SegmentOutcome(
                segment_no=1,
                pages=(1,),
                result=result_from_case(INSURED, **overrides),
                fields={"patient.phone": FieldFlag(confidence=0.5, highlight=True)},
            ),
        ),
        target=DocumentState.READY_FOR_REVIEW,
        input_tokens=1000,
        output_tokens=200,
    )


def metrics_for(o: DocumentOutcome) -> dict[str, Any]:
    return compute_metrics([(truth_doc(INSURED), o)], ehr_patient_ids=set()).to_json()


@pytest.mark.parametrize(
    ("path", "got", "truth", "expected"),
    [
        ("patient.phone", "413-555-0142", "(413) 555-0142", Outcome.CORRECT),
        ("patient.phone", "+1 413 555 0142", "(413) 555-0142", Outcome.CORRECT),
        ("patient.phone", "413-555-0143", "(413) 555-0142", Outcome.WRONG),
        ("coverage.member_id", "xqz 123-456-789", "XQZ123456789", Outcome.CORRECT),
        ("coverage.member_id", None, "XQZ123456789", Outcome.MISSING),
        ("coverage.member_id", "XQZ1", None, Outcome.HALLUCINATED),
        ("coverage.member_id", None, None, Outcome.CORRECT),
        ("referral.reason_icd10", "i4891", "I48.91", Outcome.CORRECT),
        ("referral.reason_icd10", "I10,E11.9", "E11.9,I10", Outcome.CORRECT),
        ("referral.reason_icd10", "I10", "E11.9,I10", Outcome.WRONG),
        ("patient.family_name", "  QUILLFEATHER ", "Quillfeather", Outcome.CORRECT),
        ("patient.birth_date", "1961-02-04", "1961-04-02", Outcome.WRONG),
    ],
)
def test_every_field_gets_one_outcome(
    path: str, got: str | None, truth: str | None, expected: Outcome
) -> None:
    assert compare_field(path, got, truth).outcome is expected


def test_fuzzy_is_reported_beside_strict_and_never_for_identifiers() -> None:
    near = compare_field("referrer.practice", "Example Vally Medicine", "Example Valley Medicine")
    assert near.outcome is Outcome.WRONG
    assert near.fuzzy is True
    assert compare_field("referrer.practice", "Other Clinic", "Example Valley").fuzzy is False
    assert compare_field("referrer.npi", "1234567890", "1234567893").fuzzy is None
    assert similarity("Marlow, Tobin", "tobin marlow") == 1.0


def test_counts_breakdowns_and_flagged_errors() -> None:
    body = metrics_for(outcome(**{"patient.phone": "413-555-9999", "coverage.member_id": None}))
    fields = body["overall"]["fields"]
    assert (fields["patient.phone"]["wrong"], fields["coverage.member_id"]["missed"]) == (1, 1)
    # The phone was highlighted, the missing member id was not.
    assert body["overall"]["errors_flagged"] == {"hits": 1, "total": 2, "rate": 0.5}
    # The missing member id is visibly empty, so this document hides no wrong value.
    assert body["overall"]["hidden_error"]["hits"] == 0
    assert body["overall"]["zero_edit"]["hits"] == 0
    assert body["overall"]["tokens"] == {"input": 1000, "output": 200}
    assert list(body["by_profile"]) == ["fax_fine"]
    assert list(body["by_layout"]) == ["boxed_form"]
    worst = body["worst_failures"]
    assert [w["field"] for w in worst] == ["coverage.member_id", "patient.phone"]  # unflagged first
    assert worst[0]["outcome"] == "missing"


def test_a_wrong_value_without_a_highlight_is_a_hidden_error() -> None:
    body = metrics_for(outcome(**{"referrer.practice": "Another Clinic"}))
    hidden = body["overall"]["hidden_error"]
    assert (hidden["hits"], hidden["total"]) == (1, 1)
    assert hidden["upper_95"] == 1.0  # one document proves nothing


def test_icd10_codes_score_as_a_set() -> None:
    body = metrics_for(outcome(**{"referral.reason_icd10": "I48.91,I10"}))
    icd = body["overall"]["icd10"]
    assert (icd["precision"], icd["recall"]) == (0.5, 1.0)


def test_perfect_document_needs_zero_edits_and_builds_a_valid_bundle() -> None:
    body = metrics_for(outcome())
    assert body["overall"]["zero_edit"]["rate"] == 1.0
    assert body["overall"]["fhir"]["rate"] == 1.0


def test_invalid_resources_are_named_without_their_values() -> None:
    errors = resource_errors({"resourceType": "Patient", "birthDate": "31/12/1990-secret"})
    assert errors
    assert all(e.startswith("Patient.birthDate") for e in errors)
    assert "secret" not in "".join(errors)


def test_referral_the_approval_rules_block_builds_no_bundle() -> None:
    bundle, blocked = outcome_bundle(outcome(**{"patient.family_name": None}))
    assert bundle is None
    assert blocked == 1


def test_uninsured_referral_is_valid_without_coverage() -> None:
    o = outcome().model_copy(
        update={
            "segments": (
                SegmentOutcome(segment_no=1, pages=(1,), result=result_from_case(UNINSURED)),
            )
        }
    )
    bundle, _ = outcome_bundle(o)
    assert bundle is not None
    kinds = [e["resource"]["resourceType"] for e in bundle["entry"]]
    assert "Coverage" not in kinds
    assert not [p for e in bundle["entry"] for p in resource_errors(e["resource"])]


def test_markdown_report_and_compare(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    truth = truth_doc(INSURED)
    runs = {"a": outcome(**{"referrer.npi": "1|2"}), "b": outcome()}
    for name, o in runs.items():
        metrics = compute_metrics([(truth, o)], ehr_patient_ids=set())
        write_report(tmp_path / name, metrics, [(truth, o)], RUN)
        assert (tmp_path / name / "report.md").read_text(encoding="utf-8") == render_markdown(
            metrics, RUN
        )
    report = (tmp_path / "a" / "report.md").read_text(encoding="utf-8")
    assert "1\\|2" in report  # a pipe in a value cannot break the table
    assert "## By degradation" in report

    assert main(["compare", str(tmp_path / "a"), str(tmp_path / "b")]) == 0
    printed = capsys.readouterr().out
    assert "referrer.npi: 0.0000 -> 1.0000 (+1.0000)  1/0/0 -> 0/0/0" in printed
    assert "patient.phone" not in printed


def test_compare_warns_when_documents_differ() -> None:
    body = json.loads(json.dumps({"run": RUN, **metrics_for(outcome())}))
    other = {**body, "run": {**RUN, "split": "held_out"}}
    assert compare_lines(body, other)[0].startswith("warning: runs differ in split")
