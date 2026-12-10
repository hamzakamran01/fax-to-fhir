from __future__ import annotations

from typing import Any

import pytest

from faxfhir_core.matching import MatchDecision
from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, DocType, ExtractionResult
from faxfhir_core.state import DocumentState
from faxfhir_evals.ground_truth import DocumentTruth, PageTruth, ReferralCase
from faxfhir_evals.metrics import (
    compare_field,
    compute_metrics,
    normalize_value,
    pair_segments,
    percentile,
    predicted_values,
    score_document,
    split_is_correct,
    truth_values,
)
from faxfhir_evals.outcomes import DocumentOutcome, FieldFlag, PageOutcome, SegmentOutcome

from .sample_cases import INSURED, UNINSURED

PATIENT_ID = "synthea-p1"
CASE = INSURED.model_copy(update={"synthea_patient_id": PATIENT_ID})


def result_from_case(case: ReferralCase, **overrides: str | None) -> ExtractionResult:
    """A perfect extraction of ``case``, with optional per-path replacements."""
    values: dict[str, Any] = {**truth_values(case), **overrides}
    tree: dict[str, Any] = {}
    for path, value in values.items():
        if path == "referral.reason_icd10":
            continue
        node = tree
        *parents, leaf = path.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        if value is None:
            node[leaf] = {}
        else:
            box = {"x0": 0.1, "y0": 0.1, "x1": 0.2, "y1": 0.2}
            node[leaf] = {
                "value": value,
                "confidence": 0.95,
                "evidence": {"page": 1, "bbox": box, "raw_text": value},
            }
    codes = values.get("referral.reason_icd10")
    tree.setdefault("referral", {})["reason_icd10"] = [
        {
            "value": c,
            "evidence": {"page": 1, "bbox": {"x0": 0, "y0": 0, "x1": 1, "y1": 1}, "raw_text": c},
        }
        for c in (codes.split(",") if codes else [])
    ]
    return ExtractionResult.model_validate(tree)


def truth_doc(*cases: ReferralCase, extra_pages: tuple[PageTruth, ...] = ()) -> DocumentTruth:
    pages = tuple(
        PageTruth(page_no=i, doc_type=DocType.REFERRAL_FORM, case_id=c.case_id)
        for i, c in enumerate(cases, start=1)
    )
    renumbered = tuple(
        p.model_copy(update={"page_no": len(pages) + i}) for i, p in enumerate(extra_pages, 1)
    )
    return DocumentTruth(
        document_id="doc-t-1",
        tier="clean",
        layout="boxed_form",
        seed=1,
        pages=pages + renumbered,
        cases=cases,
    )


def outcome_for(
    truth: DocumentTruth,
    results: list[ExtractionResult],
    *,
    target: DocumentState = DocumentState.READY_FOR_REVIEW,
    decision: MatchDecision = MatchDecision.EXISTING,
    fhir_id: str | None = PATIENT_ID,
    highlight: frozenset[str] = frozenset(),
    page_segments: dict[int, int | None] | None = None,
) -> DocumentOutcome:
    segment_of = page_segments or {p.page_no: p.page_no for p in truth.pages if p.case_id}
    pages = tuple(
        PageOutcome(page_no=p.page_no, doc_type=p.doc_type, segment_no=segment_of.get(p.page_no))
        for p in truth.pages
    )
    segments = tuple(
        SegmentOutcome(
            segment_no=n,
            pages=tuple(sorted(pg for pg, s in segment_of.items() if s == n)),
            result=result,
            fields={
                path: FieldFlag(confidence=0.95, highlight=path in highlight)
                for path in CRITICAL_FIELD_PATHS
            },
            match_decision=decision,
            match_fhir_id=fhir_id if decision is MatchDecision.EXISTING else None,
        )
        for n, result in enumerate(results, start=1)
    )
    return DocumentOutcome(
        document_id=truth.document_id,
        tier=truth.tier,
        pages=pages,
        segments=segments,
        target=target,
        stage_ms={"extract": 1000.0, "classify": 500.0},
        cost_usd=0.01,
    )


# --------------------------------------------------------------------------- field comparison


@pytest.mark.parametrize(
    ("path", "a", "b"),
    [
        ("patient.phone", "(413) 555-0142", "+1 413-555-0142"),
        ("referrer.npi", "1234 567 893", "1234567893"),
        ("patient.address.postal_code", "01103-2201", "01103"),
        ("coverage.member_id", "xqz-1234 56789", "XQZ123456789"),
        ("coverage.payer_name", "BCBS", "Blue Cross"),
        ("patient.family_name", "QUILLFEATHER", "Quillfeather"),
        ("referral.reason_icd10", "i48.91,E11.9", "E11.9,I48.91"),
    ],
)
def test_normalized_equivalents(path: str, a: str, b: str) -> None:
    assert normalize_value(path, a) == normalize_value(path, b)


def test_compare_field_counts_hallucinations_and_misses() -> None:
    assert compare_field("patient.phone", None, None).normalized
    hallucinated = compare_field("patient.phone", "555", None)
    assert hallucinated.hallucinated
    assert not hallucinated.normalized
    missed = compare_field("patient.phone", None, "(413) 555-0142")
    assert missed.missed
    assert not missed.exact
    near = compare_field("patient.family_name", "QUILLFEATHER", "Quillfeather")
    assert (near.exact, near.normalized) == (False, True)


def test_predicted_values_mirror_truth_paths() -> None:
    assert predicted_values(result_from_case(CASE)) == truth_values(CASE)


# --------------------------------------------------------------------------- documents


def test_perfect_document_scores_perfectly() -> None:
    truth = truth_doc(CASE)
    score = score_document(
        truth, outcome_for(truth, [result_from_case(CASE)]), ehr_patient_ids={PATIENT_ID}
    )
    assert score.critical_errors == 0
    assert all(f.normalized for f in score.fields)
    assert score.split_correct
    assert score.pages_correct == score.pages_total == 1
    assert score.match_outcomes == ((MatchDecision.EXISTING, True),)


def test_wrong_critical_field_without_highlight_is_silent() -> None:
    truth = truth_doc(CASE)
    wrong = result_from_case(CASE, **{"patient.birth_date": "1961-04-03"})
    silent = score_document(truth, outcome_for(truth, [wrong]), ehr_patient_ids=set())
    assert (silent.critical_errors, silent.silent_critical_errors) == (1, 1)

    flagged = score_document(
        truth,
        outcome_for(truth, [wrong], highlight=frozenset({"patient.birth_date"})),
        ehr_patient_ids=set(),
    )
    assert flagged.silent_critical_errors == 0

    attention = score_document(
        truth,
        outcome_for(truth, [wrong], target=DocumentState.NEEDS_ATTENTION),
        ehr_patient_ids=set(),
    )
    assert attention.silent_critical_errors == 1  # flagged for another reason, field shown as fine


def test_missing_segment_scores_every_field_as_missed() -> None:
    truth = truth_doc(CASE)
    score = score_document(truth, outcome_for(truth, []), ehr_patient_ids=set())
    assert score.critical_errors == len(CRITICAL_FIELD_PATHS)
    assert score.match_outcomes == ((None, None),)


def test_packet_pairs_segments_by_page_overlap() -> None:
    other = UNINSURED.model_copy(update={"case_id": "case-t-9"})
    truth = truth_doc(CASE, other)
    # Predicted in reverse order: segment 1 covers page 2, segment 2 covers page 1.
    outcome = outcome_for(
        truth,
        [result_from_case(other), result_from_case(CASE)],
        page_segments={1: 2, 2: 1},
    )
    paired = pair_segments(truth, outcome.segments)
    assert paired[CASE.case_id] is not None
    assert paired[CASE.case_id].segment_no == 2  # type: ignore[union-attr]
    score = score_document(truth, outcome, ehr_patient_ids=set())
    assert score.critical_errors == 0
    assert score.split_correct


def test_split_detects_merged_referrals() -> None:
    other = UNINSURED.model_copy(update={"case_id": "case-t-9"})
    truth = truth_doc(CASE, other)
    merged = outcome_for(truth, [result_from_case(CASE)], page_segments={1: 1, 2: 1})
    assert not split_is_correct(truth, merged)


def test_cover_sheet_outside_any_segment_is_a_correct_split() -> None:
    cover = PageTruth(page_no=1, doc_type=DocType.COVER_SHEET, case_id=None)
    truth = truth_doc(CASE, extra_pages=(cover,))
    outcome = outcome_for(truth, [result_from_case(CASE)], page_segments={1: 1, 2: None})
    assert split_is_correct(truth, outcome)


# --------------------------------------------------------------------------- matching


@pytest.mark.parametrize(
    ("decision", "fhir_id", "in_ehr", "expected"),
    [
        (MatchDecision.EXISTING, PATIENT_ID, True, {"true_existing": 1}),
        (MatchDecision.EXISTING, "someone-else", True, {"false_existing": 1, "missed_existing": 0}),
        (MatchDecision.EXISTING, PATIENT_ID, False, {"false_existing": 1}),
        (MatchDecision.NEW, None, False, {"true_new": 1}),
        (MatchDecision.NEW, None, True, {"missed_existing": 1}),
        (MatchDecision.POSSIBLE_DUPLICATE, None, True, {"review": 1, "missed_existing": 1}),
    ],
)
def test_match_counting(
    decision: MatchDecision, fhir_id: str | None, in_ehr: bool, expected: dict[str, int]
) -> None:
    truth = truth_doc(CASE)
    outcome = outcome_for(truth, [result_from_case(CASE)], decision=decision, fhir_id=fhir_id)
    metrics = compute_metrics([(truth, outcome)], ehr_patient_ids={PATIENT_ID} if in_ehr else set())
    counts = metrics.overall.match.to_json()
    for key, value in expected.items():
        assert counts[key] == value


# --------------------------------------------------------------------------- aggregation


def test_compute_metrics_headline_and_tiers() -> None:
    truth = truth_doc(CASE)
    good = outcome_for(truth, [result_from_case(CASE)])
    bad_truth = truth.model_copy(update={"document_id": "doc-t-2", "tier": "degraded"})
    bad = outcome_for(bad_truth, [result_from_case(CASE, **{"referrer.npi": "1234567890"})])
    failed = DocumentOutcome.failed("doc-t-3", "degraded", TimeoutError())
    failed_truth = truth.model_copy(update={"document_id": "doc-t-3", "tier": "degraded"})

    metrics = compute_metrics(
        [(truth, good), (bad_truth, bad), (failed_truth, failed)], ehr_patient_ids={PATIENT_ID}
    )
    head = metrics.headline()
    assert head["zero_critical_error_rate"] == pytest.approx(1 / 3)
    assert head["failed_documents"] == 1
    assert head["silent_critical_errors"] == 1  # the wrong NPI, sent to review unflagged
    assert metrics.by_tier["clean"].zero_critical_error.rate == 1.0
    assert metrics.by_tier["degraded"].documents == 2
    body = metrics.to_json()
    assert body["overall"]["latency_ms"] == {"p50": 1500.0, "p95": 1500.0}
    assert body["stage_latency_ms"]["extract"]["p50"] == 1000.0
    assert body["overall"]["cost_usd"]["per_referral"] == pytest.approx(0.01)
    assert body["overall"]["fields"]["referrer.npi"]["normalized"]["hits"] == 1


def test_percentile_nearest_rank() -> None:
    assert percentile([], 95) is None
    assert percentile([5.0], 95) == 5.0
    values = [float(v) for v in range(1, 101)]
    assert (percentile(values, 50), percentile(values, 95)) == (50.0, 95.0)


def test_calibration_bins_cover_all_confidences() -> None:
    truth = truth_doc(CASE)
    metrics = compute_metrics(
        [(truth, outcome_for(truth, [result_from_case(CASE)]))], ehr_patient_ids=set()
    )
    table = metrics.overall.calibration_table()
    assert sum(row["total"] for row in table) == len(CRITICAL_FIELD_PATHS)
    assert table[-1]["high"] == 1.0
