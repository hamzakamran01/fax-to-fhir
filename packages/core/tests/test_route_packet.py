"""Routing a packet with several referral segments (F6)."""

from __future__ import annotations

import datetime as dt

import pytest

from faxfhir_core.routing import FieldInput, SegmentInput, route_packet
from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, Priority
from faxfhir_core.state import DocumentState
from faxfhir_core.validators.base import Check, Status

RECEIVED = dt.datetime(2026, 12, 6, 9, tzinfo=dt.UTC)


def complete() -> list[FieldInput]:
    return [FieldInput(path, True, 0.98, Check(Status.OK, "ok")) for path in CRITICAL_FIELD_PATHS]


def without(path: str) -> list[FieldInput]:
    return [f for f in complete() if f.field_path != path] + [FieldInput(path, False, 0.0)]


def test_clean_single_segment_is_ready_for_review() -> None:
    decision = route_packet([SegmentInput(1, complete(), None)], received_at=RECEIVED)
    assert decision.target is DocumentState.READY_FOR_REVIEW
    assert decision.reasons == ()
    assert decision.priority is Priority.ROUTINE


def test_any_blocking_segment_sends_the_packet_to_attention() -> None:
    decision = route_packet(
        [
            SegmentInput(1, complete(), None),
            SegmentInput(2, without("patient.birth_date"), None),
        ],
        received_at=RECEIVED,
    )
    assert decision.target is DocumentState.NEEDS_ATTENTION
    assert "s2:patient.birth_date:missing" in decision.reasons
    assert not any(r.startswith("s1:") for r in decision.reasons)


def test_most_urgent_segment_sets_priority_and_deadline() -> None:
    decision = route_packet(
        [
            SegmentInput(1, complete(), Priority.ROUTINE),
            SegmentInput(2, complete(), Priority.STAT),
        ],
        received_at=RECEIVED,
    )
    assert decision.priority is Priority.STAT
    assert decision.sla_due_at == dict(decision.segments)[2].sla_due_at
    assert decision.sla_due_at < dict(decision.segments)[1].sla_due_at


def test_packet_level_signals_apply_to_every_segment() -> None:
    decision = route_packet(
        [SegmentInput(1, complete(), None)],
        received_at=RECEIVED,
        classification_confidence=0.1,
    )
    assert decision.target is DocumentState.NEEDS_ATTENTION
    assert "s1:classification:low_confidence" in decision.reasons


def test_empty_packet_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one"):
        route_packet([], received_at=RECEIVED)
