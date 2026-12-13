"""Document state machine (PRD section 9.2).

This module is the single source of truth for which states exist and which
transitions are legal. Persistence and the audit event for each transition are
the caller's job; this module only answers "is this transition allowed?".

Invariants (enforced by tests in ``packages/core/tests/test_state.py``):

* Only ``APPROVED`` can move to ``WRITING``. No model output can reach a write
  without a human approval in between.
* ``WRITTEN`` and ``REJECTED`` are terminal.
* ``DEAD_LETTER`` only goes back to the pipeline state it left (a supervisor
  replay, threat model R4): never to review, approval or a write.
* ``WRITE_FAILED`` may retry by returning to ``WRITING`` (idempotency makes this safe).

``DEAD_LETTER`` is not in the PRD's state list. It is added to satisfy the PRD
reliability requirement that poison documents go to a dead-letter state instead
of looping forever (see docs/PLAN.md, PRD corrections).
"""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType


class DocumentState(StrEnum):
    """Lifecycle state of an inbound document. Values are stored in Postgres as text."""

    RECEIVED = "RECEIVED"
    PREPARED = "PREPARED"
    CLASSIFIED = "CLASSIFIED"
    EXTRACTED = "EXTRACTED"
    VALIDATED = "VALIDATED"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    NEEDS_ATTENTION = "NEEDS_ATTENTION"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    WRITING = "WRITING"
    WRITTEN = "WRITTEN"
    WRITE_FAILED = "WRITE_FAILED"
    DEAD_LETTER = "DEAD_LETTER"


S = DocumentState

ALLOWED_TRANSITIONS: MappingProxyType[DocumentState, frozenset[DocumentState]] = MappingProxyType(
    {
        S.RECEIVED: frozenset({S.PREPARED, S.NEEDS_ATTENTION, S.DEAD_LETTER}),
        S.PREPARED: frozenset({S.CLASSIFIED, S.NEEDS_ATTENTION, S.DEAD_LETTER}),
        S.CLASSIFIED: frozenset({S.EXTRACTED, S.NEEDS_ATTENTION, S.DEAD_LETTER}),
        S.EXTRACTED: frozenset({S.VALIDATED, S.NEEDS_ATTENTION, S.DEAD_LETTER}),
        S.VALIDATED: frozenset({S.READY_FOR_REVIEW, S.NEEDS_ATTENTION}),
        S.READY_FOR_REVIEW: frozenset({S.APPROVED, S.REJECTED}),
        S.NEEDS_ATTENTION: frozenset({S.APPROVED, S.REJECTED}),
        S.APPROVED: frozenset({S.WRITING}),
        S.WRITING: frozenset({S.WRITTEN, S.WRITE_FAILED}),
        S.WRITE_FAILED: frozenset({S.WRITING}),
        S.WRITTEN: frozenset(),
        S.REJECTED: frozenset(),
        S.DEAD_LETTER: frozenset({S.RECEIVED, S.PREPARED, S.CLASSIFIED, S.EXTRACTED}),
    }
)
"""Map of state to the set of states it may move to. Read-only."""

REPLAYABLE_STATES: frozenset[DocumentState] = frozenset(
    {S.RECEIVED, S.PREPARED, S.CLASSIFIED, S.EXTRACTED, S.VALIDATED}
)
"""States a stage job runs from. A dead job of a document in one of these
states (or in ``DEAD_LETTER``) can be replayed."""

TERMINAL_STATES: frozenset[DocumentState] = frozenset(
    state for state, targets in ALLOWED_TRANSITIONS.items() if not targets
)


def is_allowed_transition(current: DocumentState, target: DocumentState) -> bool:
    """Return True if ``current -> target`` is a legal transition."""
    return target in ALLOWED_TRANSITIONS[current]
