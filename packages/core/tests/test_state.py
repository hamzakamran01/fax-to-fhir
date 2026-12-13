from faxfhir_core.state import (
    ALLOWED_TRANSITIONS,
    REPLAYABLE_STATES,
    TERMINAL_STATES,
    DocumentState,
    is_allowed_transition,
)


def test_every_state_has_an_entry() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(DocumentState)


def test_only_approved_can_move_to_writing() -> None:
    sources = {s for s, targets in ALLOWED_TRANSITIONS.items() if DocumentState.WRITING in targets}
    # WRITE_FAILED -> WRITING is a retry of an already approved write.
    assert sources == {DocumentState.APPROVED, DocumentState.WRITE_FAILED}


def test_no_path_skips_human_approval() -> None:
    pre_review = {
        DocumentState.RECEIVED,
        DocumentState.PREPARED,
        DocumentState.CLASSIFIED,
        DocumentState.EXTRACTED,
        DocumentState.VALIDATED,
        DocumentState.READY_FOR_REVIEW,
        DocumentState.NEEDS_ATTENTION,
    }
    for state in pre_review:
        assert not is_allowed_transition(state, DocumentState.WRITING)
        assert not is_allowed_transition(state, DocumentState.WRITTEN)


def test_terminal_states() -> None:
    assert {DocumentState.WRITTEN, DocumentState.REJECTED} == TERMINAL_STATES


def test_dead_letter_replays_only_into_the_pipeline() -> None:
    """A replay re-runs a stage; it must never skip review or reach a write."""
    targets = ALLOWED_TRANSITIONS[DocumentState.DEAD_LETTER]
    assert targets <= REPLAYABLE_STATES
    for state in targets:
        assert DocumentState.DEAD_LETTER in ALLOWED_TRANSITIONS[state]
