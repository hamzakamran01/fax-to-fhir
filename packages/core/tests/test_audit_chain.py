import dataclasses
import datetime as dt

import pytest

from faxfhir_core.audit_chain import (
    GENESIS_HASH,
    AuditDetailError,
    ChainEvent,
    check_detail,
    compute_event_hash,
    find_chain_break,
    format_timestamp,
    payload_hash,
)

T0 = dt.datetime(2026, 12, 5, 10, 0, 0, 123456, tzinfo=dt.UTC)


def make_chain(n: int) -> list[ChainEvent]:
    events: list[ChainEvent] = []
    prev = GENESIS_HASH
    for seq in range(1, n + 1):
        fields = {
            "seq": seq,
            "actor": "system:test",
            "action": "document.state_changed",
            "object_ref": f"inbound_document:{seq:04d}",
            "detail": {"from_state": "RECEIVED", "to_state": "PREPARED"},
            "payload_hash": payload_hash({"n": seq}),
            "created_at": T0 + dt.timedelta(seconds=seq),
        }
        digest = compute_event_hash(prev_hash=prev, **fields)  # type: ignore[arg-type]
        events.append(ChainEvent(prev_hash=prev, hash=digest, **fields))  # type: ignore[arg-type]
        prev = digest
    return events


def test_intact_chain_verifies() -> None:
    assert find_chain_break(make_chain(10)) is None
    assert find_chain_break([]) is None


def test_edited_field_is_detected() -> None:
    chain = make_chain(5)
    chain[2] = dataclasses.replace(chain[2], actor="user:intruder")
    found = find_chain_break(chain)
    assert found is not None
    assert (found.seq, found.reason) == (3, "hash_mismatch")


def test_edited_detail_is_detected() -> None:
    chain = make_chain(5)
    chain[1] = dataclasses.replace(chain[1], detail={"from_state": "X", "to_state": "Y"})
    found = find_chain_break(chain)
    assert found is not None
    assert found.reason == "hash_mismatch"


def test_deleted_row_is_detected() -> None:
    chain = make_chain(5)
    del chain[2]
    found = find_chain_break(chain)
    assert found is not None
    assert (found.seq, found.reason) == (4, "seq_gap")


def test_rehashed_row_breaks_the_next_link() -> None:
    """An attacker who edits a row and recomputes its hash still breaks the chain."""
    chain = make_chain(5)
    forged = dataclasses.replace(chain[1], actor="user:intruder")
    forged = dataclasses.replace(
        forged,
        hash=compute_event_hash(
            prev_hash=forged.prev_hash,
            seq=forged.seq,
            actor=forged.actor,
            action=forged.action,
            object_ref=forged.object_ref,
            detail=forged.detail,
            payload_hash=forged.payload_hash,
            created_at=forged.created_at,
        ),
    )
    chain[1] = forged
    found = find_chain_break(chain)
    assert found is not None
    assert (found.seq, found.reason) == (3, "prev_hash_mismatch")


def test_field_boundaries_are_unambiguous() -> None:
    common = {
        "prev_hash": GENESIS_HASH,
        "seq": 1,
        "object_ref": "x",
        "detail": {},
        "payload_hash": payload_hash({}),
        "created_at": T0,
    }
    a = compute_event_hash(actor="ab", action="c", **common)  # type: ignore[arg-type]
    b = compute_event_hash(actor="a", action="bc", **common)  # type: ignore[arg-type]
    assert a != b


def test_payload_hash_is_order_independent() -> None:
    assert payload_hash({"a": 1, "b": 2}) == payload_hash({"b": 2, "a": 1})


def test_detail_rejects_unknown_keys_and_non_scalars() -> None:
    assert check_detail({"from_state": "A", "count": 2}) == {"from_state": "A", "count": 2}
    with pytest.raises(AuditDetailError, match="not allowed"):
        check_detail({"patient_name": "x"})
    with pytest.raises(AuditDetailError, match="scalar"):
        check_detail({"count": [1, 2]})  # type: ignore[dict-item]


def test_timestamps_must_be_aware_and_are_normalized_to_utc() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        format_timestamp(dt.datetime(2026, 1, 1))  # noqa: DTZ001
    plus5 = dt.timezone(dt.timedelta(hours=5))
    assert format_timestamp(T0.astimezone(plus5)) == "2026-12-05T10:00:00.123456Z"
