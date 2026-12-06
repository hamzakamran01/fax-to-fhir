"""Audit log: append, chain verification, append-only trigger, tamper detection."""

from __future__ import annotations

import datetime as dt
import threading

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.audit_chain import GENESIS_HASH, AuditDetailError
from faxfhir_platform.audit import record_event, verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent

pytestmark = pytest.mark.integration


def append(session: Session, n: int) -> None:
    for i in range(n):
        record_event(
            session,
            actor="system:test",
            action="test.event",
            object_ref=f"thing:{i}",
            payload={"secret_value": f"value-{i}"},
            detail={"count": i},
        )


def test_events_chain_from_genesis(db_session: Session) -> None:
    append(db_session, 3)
    rows = db_session.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars().all()
    assert [r.seq for r in rows] == [1, 2, 3]
    assert rows[0].prev_hash == GENESIS_HASH
    assert rows[1].prev_hash == rows[0].hash
    result = verify_chain(db_session)
    assert (result.ok, result.checked) == (True, 3)


def test_payload_is_hashed_not_stored(db_session: Session) -> None:
    append(db_session, 1)
    row = db_session.execute(select(AuditEvent)).scalar_one()
    stored = " ".join(str(v) for v in row.__dict__.values())
    assert "value-0" not in stored


def test_unknown_detail_keys_are_rejected(db_session: Session) -> None:
    with pytest.raises(AuditDetailError):
        record_event(
            db_session, actor="a", action="b", object_ref="c", detail={"patient_name": "x"}
        )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET actor = 'user:intruder'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_trigger_blocks_changes(session_factory: sessionmaker[Session], statement: str) -> None:
    with session_scope(session_factory) as session:
        append(session, 2)
    with pytest.raises(DBAPIError, match="append-only"), session_scope(session_factory) as s:
        s.execute(text(statement))
    with session_scope(session_factory) as session:
        assert verify_chain(session).checked == 2


def test_tampering_with_trigger_disabled_is_detected(
    session_factory: sessionmaker[Session],
) -> None:
    with session_scope(session_factory) as session:
        append(session, 5)
    # A superuser can bypass triggers; the hash chain still exposes the edit.
    with session_scope(session_factory) as session:
        session.execute(text("SET LOCAL session_replication_role = replica"))
        session.execute(text("UPDATE audit_events SET actor = 'user:intruder' WHERE seq = 3"))
    with session_scope(session_factory) as session:
        result = verify_chain(session)
    assert result.broken_at is not None
    assert (result.broken_at.seq, result.broken_at.reason) == (3, "hash_mismatch")


def test_deleted_row_is_detected(session_factory: sessionmaker[Session]) -> None:
    with session_scope(session_factory) as session:
        append(session, 4)
    with session_scope(session_factory) as session:
        session.execute(text("SET LOCAL session_replication_role = replica"))
        session.execute(text("DELETE FROM audit_events WHERE seq = 2"))
    with session_scope(session_factory) as session:
        result = verify_chain(session)
    assert result.broken_at is not None
    assert result.broken_at.reason == "seq_gap"


def test_concurrent_appends_never_fork_the_chain(
    session_factory: sessionmaker[Session],
) -> None:
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            for _ in range(10):
                with session_scope(session_factory) as session:
                    append(session, 1)
        except BaseException as exc:  # pragma: no cover  (reported below)
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with session_scope(session_factory) as session:
        result = verify_chain(session)
    assert (result.ok, result.checked) == (True, 60)


def append_then_crash(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        append(session, 1)
        raise RuntimeError("business change failed")


def test_rolled_back_event_leaves_no_gap(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(RuntimeError):
        append_then_crash(session_factory)
    with session_scope(session_factory) as session:
        append(session, 1)
        assert verify_chain(session).ok
        assert session.execute(select(AuditEvent.seq)).scalar_one() == 1


def test_timestamps_round_trip_with_microseconds(db_session: Session) -> None:
    when = dt.datetime(2026, 12, 5, 1, 2, 3, 999999, tzinfo=dt.UTC)
    record_event(db_session, actor="a", action="b", object_ref="c", now=when)
    db_session.expire_all()
    assert verify_chain(db_session).ok
