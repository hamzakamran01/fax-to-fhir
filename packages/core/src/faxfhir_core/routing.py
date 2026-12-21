"""Confidence, routing, priority and SLA (PRD F6). Pure code, explainable by design.

Field confidence = model confidence x validator factor x OCR-agreement factor.
Each factor comes from the versioned thresholds file, and every factor is kept
in the result so the review UI can say *why* a field is highlighted.

A document goes to ``NEEDS_ATTENTION`` (with reason codes) when:

* a critical field is missing, invalid, disputed by the second reader, or below
  ``critical_min_confidence``;
* patient matching ended in ``possible_duplicate`` (a human must pick) or
  ``insufficient_data`` (a human must identify the patient);
* page classification confidence is low;
* any page needs a re-fax.

Otherwise it is ``READY_FOR_REVIEW``. Confidence never approves anything: it
only orders the queue and highlights fields (no auto-approval in v1).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from faxfhir_core.config import Thresholds, load_thresholds
from faxfhir_core.matching import MatchDecision
from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, Priority
from faxfhir_core.second_read import Verdict
from faxfhir_core.state import DocumentState
from faxfhir_core.validators.agreement import Agreement
from faxfhir_core.validators.base import Check, Status

PRIORITY_RANK = {Priority.STAT: 0, Priority.URGENT: 1, Priority.ROUTINE: 2}


@dataclass(frozen=True, slots=True)
class FieldInput:
    field_path: str
    has_value: bool
    model_confidence: float
    check: Check | None = None
    """Validator result; None when no validator applies to this field."""
    agreement: Agreement | None = None
    """OCR agreement; None when not computed (for example no OCR for that page)."""
    second_read: Verdict | None = None
    """Independent second read (ADR 0024); None when it did not run for this field."""


@dataclass(frozen=True, slots=True)
class FieldAssessment:
    field_path: str
    confidence: float
    validator_factor: float
    agreement_factor: float
    critical: bool
    highlight: bool
    reason: str | None
    """``missing``, ``invalid:<code>``, ``readers_disagree`` or ``low_confidence``."""


def assess_field(field: FieldInput, cfg: Thresholds | None = None) -> FieldAssessment:
    config = cfg or load_thresholds()
    routing = config.routing
    critical = field.field_path in CRITICAL_FIELD_PATHS

    if not field.has_value:
        return FieldAssessment(
            field_path=field.field_path,
            confidence=0.0,
            validator_factor=routing.validator_factor.missing,
            agreement_factor=0.0,
            critical=critical,
            highlight=critical,
            reason="missing" if critical else None,
        )

    status = field.check.status if field.check else Status.OK
    validator_factor = float(getattr(routing.validator_factor, status.value))
    if field.agreement is None:
        agreement_factor = 1.0
    elif not field.agreement.ocr_found:
        agreement_factor = routing.agreement_factor_no_ocr
    elif (
        field.agreement.agrees
        and field.agreement.score >= config.ocr_agreement.agree_at
        and field.agreement.ocr_confidence >= config.ocr_agreement.confirm_min_confidence
    ):
        agreement_factor = 1.0
    else:  # an identifier one character off, however similar, or one the OCR only guessed
        agreement_factor = min(field.agreement.score, routing.agreement_factor_mismatch)

    disputed = field.second_read is Verdict.DIFFERS
    if disputed:
        agreement_factor = min(agreement_factor, routing.agreement_factor_mismatch)

    confidence = round(field.model_confidence * validator_factor * agreement_factor, 4)
    reason: str | None = None
    if status is Status.INVALID and field.check is not None:
        reason = f"invalid:{field.check.code}"
    elif disputed:
        reason = "readers_disagree"
    elif critical and confidence < routing.critical_min_confidence:
        reason = "low_confidence"
    return FieldAssessment(
        field_path=field.field_path,
        confidence=confidence,
        validator_factor=validator_factor,
        agreement_factor=round(agreement_factor, 4),
        critical=critical,
        highlight=confidence < routing.highlight_below or reason is not None,
        reason=reason,
    )


@dataclass(frozen=True, slots=True)
class RoutingDecision:
    target: DocumentState
    reasons: tuple[str, ...]
    """Document-level reason codes, for example ``patient.birth_date:missing``."""
    fields: tuple[FieldAssessment, ...]
    priority: Priority
    sla_due_at: dt.datetime
    thresholds_version: str


def route_document(
    fields: Sequence[FieldInput],
    *,
    received_at: dt.datetime,
    priority: Priority | None,
    match_decision: MatchDecision | None,
    classification_confidence: float | None = None,
    needs_refax: bool = False,
    cfg: Thresholds | None = None,
) -> RoutingDecision:
    config = cfg or load_thresholds()
    assessed = tuple(assess_field(f, config) for f in fields)
    seen = {a.field_path for a in assessed}

    reasons: list[str] = [
        f"{path}:missing" for path in CRITICAL_FIELD_PATHS if path not in seen
    ]  # a critical field the extraction did not even report
    reasons += [f"{a.field_path}:{a.reason}" for a in assessed if a.critical and a.reason]
    reasons += [f"{a.field_path}:{a.reason}" for a in assessed if not a.critical and a.reason]
    if match_decision in (MatchDecision.POSSIBLE_DUPLICATE, MatchDecision.INSUFFICIENT_DATA):
        reasons.append(f"patient_match:{match_decision.value}")
    if (
        classification_confidence is not None
        and classification_confidence < config.routing.classification_min_confidence
    ):
        reasons.append("classification:low_confidence")
    if needs_refax:
        reasons.append("pages:needs_refax")

    blocking = [
        r
        for r in reasons
        if r.split(":", 1)[0] in CRITICAL_FIELD_PATHS
        or r.startswith(("patient_match:", "classification:", "pages:"))
    ]
    effective = priority or Priority.ROUTINE
    return RoutingDecision(
        target=DocumentState.NEEDS_ATTENTION if blocking else DocumentState.READY_FOR_REVIEW,
        reasons=tuple(reasons),
        fields=assessed,
        priority=effective,
        sla_due_at=sla_due_at(received_at, effective, config),
        thresholds_version=config.version,
    )


def sla_due_at(
    received_at: dt.datetime, priority: Priority, cfg: Thresholds | None = None
) -> dt.datetime:
    if received_at.tzinfo is None:
        raise ValueError("received_at must be timezone-aware")
    hours = getattr((cfg or load_thresholds()).sla_hours, priority.value)
    return received_at + dt.timedelta(hours=float(hours))


def queue_sort_key(
    priority: Priority, sla_due: dt.datetime, received_at: dt.datetime
) -> tuple[int, dt.datetime, dt.datetime]:
    """STAT first, then urgent, then routine; within a level, the earliest deadline first."""
    return (PRIORITY_RANK[priority], sla_due, received_at)


def is_overdue(sla_due: dt.datetime, now: dt.datetime) -> bool:
    return now >= sla_due


class SlaStatus(StrEnum):
    OVERDUE = "overdue"
    DUE_SOON = "due_soon"
    ON_TRACK = "on_track"


DUE_SOON_WINDOW = dt.timedelta(hours=1)


def sla_status(
    sla_due: dt.datetime, now: dt.datetime, *, due_soon: dt.timedelta = DUE_SOON_WINDOW
) -> SlaStatus:
    """Badge for the review queue: overdue, due within ``due_soon``, or on track."""
    if is_overdue(sla_due, now):
        return SlaStatus.OVERDUE
    if sla_due - now <= due_soon:
        return SlaStatus.DUE_SOON
    return SlaStatus.ON_TRACK


@dataclass(frozen=True, slots=True)
class SegmentInput:
    """Routing input for one referral segment of a packet."""

    segment_no: int
    fields: Sequence[FieldInput]
    priority: Priority | None
    """Explicit priority written on that referral, if any."""
    match_decision: MatchDecision | None = None


@dataclass(frozen=True, slots=True)
class PacketDecision:
    target: DocumentState
    reasons: tuple[str, ...]
    """Reason codes prefixed with the segment, for example ``s1:patient.birth_date:missing``."""
    segments: tuple[tuple[int, RoutingDecision], ...]
    priority: Priority
    sla_due_at: dt.datetime
    thresholds_version: str


def route_packet(
    segments: Sequence[SegmentInput],
    *,
    received_at: dt.datetime,
    classification_confidence: float | None = None,
    needs_refax: bool = False,
    cfg: Thresholds | None = None,
) -> PacketDecision:
    """Route a document with one or more referral segments.

    Each segment is routed on its own; the document needs attention when any
    segment does. The most urgent segment sets the priority and the deadline.
    """
    if not segments:
        raise ValueError("route_packet needs at least one referral segment")
    config = cfg or load_thresholds()
    decisions = tuple(
        (
            s.segment_no,
            route_document(
                s.fields,
                received_at=received_at,
                priority=s.priority,
                match_decision=s.match_decision,
                classification_confidence=classification_confidence,
                needs_refax=needs_refax,
                cfg=config,
            ),
        )
        for s in segments
    )
    reasons = tuple(f"s{n}:{r}" for n, d in decisions for r in d.reasons)
    attention = any(d.target is DocumentState.NEEDS_ATTENTION for _, d in decisions)
    priority = min((d.priority for _, d in decisions), key=PRIORITY_RANK.__getitem__)
    return PacketDecision(
        target=DocumentState.NEEDS_ATTENTION if attention else DocumentState.READY_FOR_REVIEW,
        reasons=reasons,
        segments=decisions,
        priority=priority,
        sla_due_at=min(d.sla_due_at for _, d in decisions),
        thresholds_version=config.version,
    )
