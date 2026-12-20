"""Scoring (docs/EVALS.md section 3): compare pipeline outcomes with exact ground truth.

Every metric is a count first and a rate second, so a report can show both and
a reader can check the arithmetic. Field values are compared two ways:

* **exact**: the extracted value, as stored, equals the printed truth;
* **normalized**: both sides pass the same canonical form the validators use
  (digits for phones and NPIs, five-digit ZIP, payer id for payer names, and so
  on). The PRD target "critical fields correct after validation" uses this one.

A ``None`` on both sides is correct (the field is not on the fax). Every field gets
exactly one :class:`Outcome`: correct, wrong, missing (expected, not extracted) or
hallucinated (nothing on the fax, something extracted). Only "correct" scores.

Names, addresses and free text also get a fuzzy rate (token-sorted similarity of at
least :data:`FUZZY_THRESHOLD`). It is reported beside the strict rates and never used
in a headline number, so a near miss cannot hide an error.

Packets: each truth referral is paired with the predicted referral segment that
shares most of its pages; an unpaired truth referral scores every field as missed.

Patient matching end to end: the eval EHR holds a known subset of patients, so the
correct answer is ``existing`` (with that patient's id) or ``new``.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
import re
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from enum import Enum, StrEnum
from typing import Any

from faxfhir_core.matching import MatchDecision
from faxfhir_core.reference.payers import normalize_payer, normalize_text
from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, ExtractionResult
from faxfhir_core.state import DocumentState
from faxfhir_core.validation import iter_fields
from faxfhir_evals.bounds import upper_limit
from faxfhir_evals.fhir_validity import ValidityCounts, add_outcome
from faxfhir_evals.ground_truth import DocumentTruth, ReferralCase
from faxfhir_evals.outcomes import DocumentOutcome, FieldFlag, SegmentOutcome

METRICS_FORMAT = "1"
ICD10_PATH = "referral.reason_icd10"
CALIBRATION_BINS = (0.0, 0.5, 0.7, 0.8, 0.9, 0.95, 1.0001)
FUZZY_THRESHOLD = 0.9
FUZZY_PATHS = frozenset(
    {
        "patient.given_name",
        "patient.family_name",
        "patient.address.line",
        "patient.address.city",
        "coverage.payer_name",
        "referrer.name",
        "referrer.practice",
        "referral.specialty",
        "referral.service",
        "referral.reason_text",
    }
)
"""Fields a person would accept with a small spelling difference. Never ids, dates or codes."""
WORST_FAILURES = 10

# --------------------------------------------------------------------------- normalization

_DIGITS = re.compile(r"\D")
_ALNUM = re.compile(r"[^A-Z0-9]")


def _digits(value: str) -> str:
    return _DIGITS.sub("", value)


def _phone(value: str) -> str:
    digits = _digits(value)
    return digits[-10:] if len(digits) >= 10 else digits


def _compact(value: str) -> str:
    return _ALNUM.sub("", value.upper())


def _payer(value: str) -> str:
    payer = normalize_payer(value)
    return payer.id if payer else normalize_text(value)


_NORMALIZERS: dict[str, Callable[[str], str]] = {
    "patient.phone": _phone,
    "referrer.phone": _phone,
    "referrer.fax": _phone,
    "patient.address.postal_code": lambda v: _digits(v)[:5],
    "patient.address.state": lambda v: v.strip().upper(),
    "referrer.npi": _digits,
    "coverage.member_id": _compact,
    "coverage.group_number": _compact,
    "coverage.payer_name": _payer,
    ICD10_PATH: lambda v: ",".join(sorted(_compact(c) for c in v.split(",") if c.strip())),
}


def normalize_value(path: str, value: str | None) -> str | None:
    """Canonical form used by the ``normalized`` comparison. Empty results count as None."""
    if value is None:
        return None
    normalized = _NORMALIZERS.get(path, normalize_text)(value)
    return normalized or None


def similarity(a: str, b: str) -> float:
    """Token-sorted similarity in [0, 1]: word order and case do not matter."""
    left = " ".join(sorted(normalize_text(a).split()))
    right = " ".join(sorted(normalize_text(b).split()))
    return SequenceMatcher(None, left, right).ratio()


def _plain(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    text = str(value).strip()
    return text or None


def predicted_values(result: ExtractionResult) -> dict[str, str | None]:
    """Dotted path to plain string, the same shape as :meth:`ReferralCase.field_values`."""
    values = {
        path: _plain(item.value)
        for path, item in iter_fields(result)
        if not path.startswith(ICD10_PATH)  # indexed codes are compared as one set below
    }
    codes = [c.value for c in result.referral.reason_icd10 if c.value]
    values[ICD10_PATH] = ",".join(codes) or None
    return values


def truth_values(case: ReferralCase) -> dict[str, str | None]:
    values = case.field_values()
    values[ICD10_PATH] = ",".join(case.referral.reason_icd10) or None
    return values


# --------------------------------------------------------------------------- counters


@dataclass(slots=True)
class Ratio:
    hits: int = 0
    total: int = 0

    def add(self, hit: bool) -> None:
        self.hits += int(hit)
        self.total += 1

    @property
    def rate(self) -> float | None:
        return self.hits / self.total if self.total else None

    def to_json(self) -> dict[str, Any]:
        return {"hits": self.hits, "total": self.total, "rate": _round(self.rate)}


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


@dataclass(slots=True)
class FieldScore:
    exact: Ratio = field(default_factory=Ratio)
    normalized: Ratio = field(default_factory=Ratio)
    hallucinated: int = 0
    """Truth has no value, the pipeline produced one."""
    missed: int = 0
    """Truth has a value, the pipeline produced none."""
    wrong: int = 0
    """Both have a value and they differ after normalization."""
    expected: int = 0
    """Documents where the truth has a value (the denominator for misses)."""
    fuzzy: Ratio = field(default_factory=Ratio)

    def to_json(self) -> dict[str, Any]:
        return {
            "exact": self.exact.to_json(),
            "normalized": self.normalized.to_json(),
            "hallucinated": self.hallucinated,
            "missed": self.missed,
            "wrong": self.wrong,
            "expected": self.expected,
            "fuzzy": self.fuzzy.to_json() if self.fuzzy.total else None,
        }


class Outcome(StrEnum):
    CORRECT = "correct"
    WRONG = "wrong"
    MISSING = "missing"
    HALLUCINATED = "hallucinated"


@dataclass(frozen=True, slots=True)
class FieldComparison:
    path: str
    exact: bool
    normalized: bool
    hallucinated: bool
    missed: bool
    expected: str | None = None
    got: str | None = None
    fuzzy: bool | None = None
    """None for fields where only an exact value is acceptable."""
    highlighted: bool = False
    """The reviewer is pointed at this field."""

    @property
    def outcome(self) -> Outcome:
        if self.normalized:
            return Outcome.CORRECT
        if self.missed:
            return Outcome.MISSING
        return Outcome.HALLUCINATED if self.hallucinated else Outcome.WRONG


def compare_field(path: str, predicted: str | None, truth: str | None) -> FieldComparison:
    exact = predicted == truth
    normalized = normalize_value(path, predicted) == normalize_value(path, truth)
    fuzzy: bool | None = None
    if path in FUZZY_PATHS:
        fuzzy = normalized or (
            predicted is not None
            and truth is not None
            and similarity(predicted, truth) >= FUZZY_THRESHOLD
        )
    return FieldComparison(
        path=path,
        exact=exact,
        normalized=normalized,
        hallucinated=truth is None and predicted is not None,
        missed=truth is not None and predicted is None,
        expected=truth,
        got=predicted,
        fuzzy=fuzzy,
    )


# --------------------------------------------------------------------------- pairing


def pair_segments(
    truth: DocumentTruth, segments: Sequence[SegmentOutcome]
) -> dict[str, SegmentOutcome | None]:
    """Truth case id to the predicted segment sharing most of its pages (greedy, one-to-one)."""
    pages_by_case: dict[str, set[int]] = defaultdict(set)
    for page in truth.pages:
        if page.case_id is not None:
            pages_by_case[page.case_id].add(page.page_no)
    overlaps = sorted(
        (
            (len(pages_by_case[case.case_id] & set(seg.pages)), case.case_id, seg.segment_no)
            for case in truth.cases
            for seg in segments
        ),
        reverse=True,
    )
    by_number = {s.segment_no: s for s in segments}
    paired: dict[str, SegmentOutcome | None] = {case.case_id: None for case in truth.cases}
    used: set[int] = set()
    for overlap, case_id, segment_no in overlaps:
        if overlap == 0 or paired[case_id] is not None or segment_no in used:
            continue
        paired[case_id] = by_number[segment_no]
        used.add(segment_no)
    return paired


def split_is_correct(truth: DocumentTruth, outcome: DocumentOutcome) -> bool:
    """The predicted page grouping equals the truth grouping (labels of groups ignored)."""
    predicted = {p.page_no: p.segment_no for p in outcome.pages}
    if set(predicted) != {p.page_no for p in truth.pages}:
        return False

    def groups(key: Mapping[int, object]) -> set[frozenset[int]]:
        by_key: dict[object, set[int]] = defaultdict(set)
        for page, k in key.items():
            by_key[("none", page) if k is None else k].add(page)
        return {frozenset(v) for v in by_key.values()}

    expected = {p.page_no: p.case_id for p in truth.pages}
    return groups(expected) == groups(predicted)


# --------------------------------------------------------------------------- per document


@dataclass(frozen=True, slots=True)
class DocumentScore:
    document_id: str
    tier: str
    failed: bool
    fields: tuple[FieldComparison, ...]
    critical_errors: int
    silent_critical_errors: int
    """Critical fields that are wrong and shown to the reviewer without a highlight."""
    pages_correct: int
    pages_total: int
    split_correct: bool
    match_outcomes: tuple[tuple[MatchDecision | None, bool | None], ...]
    """Per truth referral: (decision, correct patient when ``existing``)."""
    match_expected_existing: tuple[bool, ...]
    needs_attention: bool
    total_ms: float
    cost_usd: float
    tokens: tuple[int, int]
    """(input, output) model tokens."""
    referral_segments: int
    calibration: tuple[tuple[float, bool], ...]
    """(confidence, normalized-correct) for every field with a printed value."""


def _flag(segment: SegmentOutcome | None, path: str) -> FieldFlag | None:
    """The router's flag for a field; the code list is as sure as its weakest code."""
    if segment is None:
        return None
    if path != ICD10_PATH:
        return segment.fields.get(path)
    flags = [f for p, f in segment.fields.items() if p.startswith(f"{ICD10_PATH}[")]
    return min(flags, key=lambda f: f.confidence) if flags else None


def _codes(value: str | None) -> set[str]:
    return {_compact(c) for c in (value or "").split(",") if c.strip()}


def score_document(
    truth: DocumentTruth, outcome: DocumentOutcome, *, ehr_patient_ids: Collection[str]
) -> DocumentScore:
    truth_pages = {p.page_no: p.doc_type for p in truth.pages}
    predicted_pages = {p.page_no: p.doc_type for p in outcome.pages}
    pages_correct = sum(predicted_pages.get(n) is t for n, t in truth_pages.items())

    comparisons: list[FieldComparison] = []
    critical_errors = silent = 0
    calibration: list[tuple[float, bool]] = []
    matches: list[tuple[MatchDecision | None, bool | None]] = []
    expected_existing: list[bool] = []
    sent_to_review = outcome.target is DocumentState.READY_FOR_REVIEW

    for case_id, segment in pair_segments(truth, outcome.segments).items():
        case = next(c for c in truth.cases if c.case_id == case_id)
        expected = truth_values(case)
        predicted = predicted_values(segment.result) if segment else {}
        for path, truth_value in expected.items():
            cmp = compare_field(path, predicted.get(path), truth_value)
            flag = _flag(segment, path)
            highlighted = segment is None or bool(flag and flag.highlight)
            comparisons.append(replace(cmp, highlighted=highlighted))
            if path in CRITICAL_FIELD_PATHS and not cmp.normalized:
                critical_errors += 1
                # Counted in every document. A referral flagged for another reason still shows
                # this field as fine, and that is where a reviewer would miss it.
                if (flag is None and sent_to_review) or (flag and not flag.highlight):
                    silent += 1
            if flag is not None and truth_value is not None:
                calibration.append((flag.confidence, cmp.normalized))

        in_ehr = case.synthea_patient_id is not None and case.synthea_patient_id in ehr_patient_ids
        expected_existing.append(in_ehr)
        if segment is None or segment.match_decision is None:
            matches.append((None, None))
        elif segment.match_decision is MatchDecision.EXISTING:
            right_patient = segment.match_fhir_id == case.synthea_patient_id
            matches.append((segment.match_decision, right_patient))
        else:
            matches.append((segment.match_decision, None))

    return DocumentScore(
        document_id=truth.document_id,
        tier=truth.tier,
        failed=outcome.error is not None,
        fields=tuple(comparisons),
        critical_errors=critical_errors,
        silent_critical_errors=silent,
        pages_correct=pages_correct,
        pages_total=len(truth_pages),
        split_correct=split_is_correct(truth, outcome),
        match_outcomes=tuple(matches),
        match_expected_existing=tuple(expected_existing),
        needs_attention=outcome.target is DocumentState.NEEDS_ATTENTION,
        total_ms=outcome.total_ms,
        cost_usd=outcome.cost_usd,
        tokens=(outcome.input_tokens, outcome.output_tokens),
        referral_segments=sum(1 for s in outcome.segments),
        calibration=tuple(calibration),
    )


# --------------------------------------------------------------------------- aggregation


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100); None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass(slots=True)
class MatchCounts:
    true_existing: int = 0
    """``existing`` with the right patient."""
    false_existing: int = 0
    """``existing`` with the wrong patient, or for a patient the EHR does not have."""
    missed_existing: int = 0
    """The EHR has the patient, but the decision was not ``existing``."""
    true_new: int = 0
    review: int = 0
    """``possible_duplicate`` or ``insufficient_data``: a human decides."""

    @property
    def precision(self) -> float | None:
        decided = self.true_existing + self.false_existing
        return self.true_existing / decided if decided else None

    @property
    def recall(self) -> float | None:
        expected = self.true_existing + self.missed_existing
        return self.true_existing / expected if expected else None

    def add(self, decision: MatchDecision | None, correct: bool | None, in_ehr: bool) -> None:
        if decision is MatchDecision.EXISTING:
            if correct and in_ehr:
                self.true_existing += 1
            else:
                self.false_existing += 1
            return
        if decision in (MatchDecision.POSSIBLE_DUPLICATE, MatchDecision.INSUFFICIENT_DATA):
            self.review += 1
        elif decision is MatchDecision.NEW and not in_ehr:
            self.true_new += 1
        if in_ehr:
            self.missed_existing += 1

    def to_json(self) -> dict[str, Any]:
        return {
            "true_existing": self.true_existing,
            "false_existing": self.false_existing,
            "missed_existing": self.missed_existing,
            "true_new": self.true_new,
            "review": self.review,
            "precision": _round(self.precision),
            "recall": _round(self.recall),
        }


@dataclass(slots=True)
class Aggregate:
    documents: int = 0
    failed: int = 0
    fields: dict[str, FieldScore] = field(default_factory=lambda: defaultdict(FieldScore))
    critical: Ratio = field(default_factory=Ratio)
    all_fields: Ratio = field(default_factory=Ratio)
    zero_critical_error: Ratio = field(default_factory=Ratio)
    silent_critical_errors: int = 0
    classification: Ratio = field(default_factory=Ratio)
    split: Ratio = field(default_factory=Ratio)
    needs_attention: Ratio = field(default_factory=Ratio)
    match: MatchCounts = field(default_factory=MatchCounts)
    latency_ms: list[float] = field(default_factory=list)
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    zero_edit: Ratio = field(default_factory=Ratio)
    """Documents where every field is right: the reviewer would only press approve."""
    hidden_error: Ratio = field(default_factory=Ratio)
    """Documents showing at least one wrong value without a highlight (failed ones excluded)."""
    errors_flagged: Ratio = field(default_factory=Ratio)
    """Of the fields that are not correct, how many the reviewer is pointed at."""
    icd10: list[int] = field(default_factory=lambda: [0, 0, 0])
    """Codes: true positives, false positives, false negatives."""
    fhir: ValidityCounts = field(default_factory=ValidityCounts)
    referral_segments: int = 0
    calibration: list[tuple[float, bool]] = field(default_factory=list)

    def add(self, score: DocumentScore) -> None:
        self.documents += 1
        self.failed += int(score.failed)
        for cmp in score.fields:
            fs = self.fields[cmp.path]
            fs.exact.add(cmp.exact)
            fs.normalized.add(cmp.normalized)
            fs.hallucinated += int(cmp.hallucinated)
            fs.missed += int(cmp.missed)
            fs.wrong += int(cmp.outcome is Outcome.WRONG)
            fs.expected += int(cmp.expected is not None)
            if cmp.fuzzy is not None:
                fs.fuzzy.add(cmp.fuzzy)
            if cmp.outcome is not Outcome.CORRECT:
                self.errors_flagged.add(cmp.highlighted)
            if cmp.path == ICD10_PATH:
                want, got = _codes(cmp.expected), _codes(cmp.got)
                for slot, count in enumerate((want & got, got - want, want - got)):
                    self.icd10[slot] += len(count)
            self.all_fields.add(cmp.normalized)
            if cmp.path in CRITICAL_FIELD_PATHS:
                self.critical.add(cmp.normalized)
        self.zero_critical_error.add(score.critical_errors == 0 and not score.failed)
        self.zero_edit.add(
            not score.failed
            and score.split_correct
            and score.pages_correct == score.pages_total
            and all(c.normalized for c in score.fields)
        )
        if not score.failed:
            # An empty field is visibly empty; a wrong value looks like a right one.
            self.hidden_error.add(
                any(
                    c.outcome in (Outcome.WRONG, Outcome.HALLUCINATED) and not c.highlighted
                    for c in score.fields
                )
            )
        self.input_tokens += score.tokens[0]
        self.output_tokens += score.tokens[1]
        self.silent_critical_errors += score.silent_critical_errors
        self.classification.hits += score.pages_correct
        self.classification.total += score.pages_total
        self.split.add(score.split_correct)
        self.needs_attention.add(score.needs_attention)
        for (decision, correct), in_ehr in zip(
            score.match_outcomes, score.match_expected_existing, strict=True
        ):
            self.match.add(decision, correct, in_ehr)
        if not score.failed:
            self.latency_ms.append(score.total_ms)
        self.cost_usd += score.cost_usd
        self.referral_segments += score.referral_segments
        self.calibration.extend(score.calibration)

    def calibration_table(self) -> list[dict[str, Any]]:
        rows = []
        for low, high in itertools.pairwise(CALIBRATION_BINS):
            ratio = Ratio()
            for confidence, correct in self.calibration:
                if low <= confidence < high:
                    ratio.add(correct)
            rows.append({"low": low, "high": min(high, 1.0), **ratio.to_json()})
        return rows

    def _icd10_json(self) -> dict[str, Any]:
        tp, fp, fn = self.icd10
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None
        return {
            "precision": _round(precision),
            "recall": _round(recall),
            "f1": _round(f1),
            "codes_expected": tp + fn,
        }

    def to_json(self) -> dict[str, Any]:
        return {
            "documents": self.documents,
            "failed": self.failed,
            "critical_fields": self.critical.to_json(),
            "all_fields": self.all_fields.to_json(),
            "zero_critical_error": self.zero_critical_error.to_json(),
            "silent_critical_errors": self.silent_critical_errors,
            "zero_edit": self.zero_edit.to_json(),
            "hidden_error": self.hidden_error.to_json()
            | {"upper_95": _round(upper_limit(self.hidden_error.hits, self.hidden_error.total))},
            "errors_flagged": self.errors_flagged.to_json(),
            "icd10": self._icd10_json(),
            "fhir": self.fhir.to_json(),
            "tokens": {"input": self.input_tokens, "output": self.output_tokens},
            "classification": self.classification.to_json(),
            "split": self.split.to_json(),
            "needs_attention": self.needs_attention.to_json(),
            "match": self.match.to_json(),
            "latency_ms": {
                "p50": _round(percentile(self.latency_ms, 50)),
                "p95": _round(percentile(self.latency_ms, 95)),
            },
            "cost_usd": {
                "total": round(self.cost_usd, 6),
                "per_referral": (
                    round(self.cost_usd / self.referral_segments, 6)
                    if self.referral_segments
                    else None
                ),
            },
            "fields": {path: fs.to_json() for path, fs in sorted(self.fields.items())},
            "calibration": self.calibration_table(),
        }


@dataclass(frozen=True, slots=True)
class EvalMetrics:
    overall: Aggregate
    by_tier: Mapping[str, Aggregate]
    by_profile: Mapping[str, Aggregate]
    by_layout: Mapping[str, Aggregate]
    worst: Sequence[Mapping[str, Any]]
    stage_latency_ms: Mapping[str, Mapping[str, float | None]]

    def headline(self) -> dict[str, float | None]:
        """The numbers the CI gate and the README table use."""
        o = self.overall
        return {
            "critical_field_accuracy": o.critical.rate,
            "field_accuracy": o.all_fields.rate,
            "zero_critical_error_rate": o.zero_critical_error.rate,
            "classification_accuracy": o.classification.rate,
            "split_accuracy": o.split.rate,
            "match_precision": o.match.precision,
            "match_recall": o.match.recall,
            "silent_critical_errors": float(o.silent_critical_errors),
            "failed_documents": float(o.failed),
        }

    def to_json(self) -> dict[str, Any]:
        return {
            "format": METRICS_FORMAT,
            "headline": {k: _round(v) for k, v in self.headline().items()},
            "overall": self.overall.to_json(),
            "by_tier": {tier: agg.to_json() for tier, agg in sorted(self.by_tier.items())},
            "by_profile": _breakdown(self.by_profile),
            "by_layout": _breakdown(self.by_layout),
            "worst_failures": list(self.worst),
            "stage_latency_ms": self.stage_latency_ms,
        }


def _breakdown(groups: Mapping[str, Aggregate]) -> dict[str, Any]:
    return {
        name: {
            "documents": agg.documents,
            "critical_fields": agg.critical.to_json(),
            "all_fields": agg.all_fields.to_json(),
            "zero_critical_error": agg.zero_critical_error.to_json(),
        }
        for name, agg in sorted(groups.items())
    }


def worst_failures(scores: Sequence[DocumentScore]) -> list[dict[str, Any]]:
    """The errors a reviewer would care about most: unflagged first, then critical."""
    failures = [
        (cmp.highlighted, cmp.path not in CRITICAL_FIELD_PATHS, score, cmp)
        for score in scores
        for cmp in score.fields
        if cmp.outcome is not Outcome.CORRECT
    ]
    failures.sort(key=lambda f: (f[0], f[1], f[2].document_id, f[3].path))
    return [
        {
            "document_id": score.document_id,
            "tier": score.tier,
            "field": cmp.path,
            "outcome": cmp.outcome.value,
            "expected": cmp.expected,
            "got": cmp.got,
            "flagged": highlighted,
        }
        for highlighted, _, score, cmp in failures[:WORST_FAILURES]
    ]


def compute_metrics(
    pairs: Iterable[tuple[DocumentTruth, DocumentOutcome]], *, ehr_patient_ids: Collection[str]
) -> EvalMetrics:
    overall = Aggregate()
    by_tier: dict[str, Aggregate] = defaultdict(Aggregate)
    by_profile: dict[str, Aggregate] = defaultdict(Aggregate)
    by_layout: dict[str, Aggregate] = defaultdict(Aggregate)
    scores: list[DocumentScore] = []
    stage_times: dict[str, list[float]] = defaultdict(list)
    for truth, outcome in pairs:
        score = score_document(truth, outcome, ehr_patient_ids=ehr_patient_ids)
        scores.append(score)
        overall.add(score)
        add_outcome(overall.fhir, outcome)
        by_tier[truth.tier].add(score)
        by_profile[outcome.profile or "unknown"].add(score)
        by_layout[truth.layout].add(score)
        for stage, ms in outcome.stage_ms.items():
            stage_times[stage].append(ms)
    stage_latency = {
        stage: {"p50": _round(percentile(v, 50)), "p95": _round(percentile(v, 95))}
        for stage, v in sorted(stage_times.items())
    }
    return EvalMetrics(
        overall=overall,
        by_tier=dict(by_tier),
        by_profile=dict(by_profile),
        by_layout=dict(by_layout),
        worst=worst_failures(scores),
        stage_latency_ms=stage_latency,
    )


__all__ = [
    "DocumentScore",
    "EvalMetrics",
    "compare_field",
    "compute_metrics",
    "normalize_value",
    "pair_segments",
    "percentile",
    "predicted_values",
    "score_document",
    "split_is_correct",
]
