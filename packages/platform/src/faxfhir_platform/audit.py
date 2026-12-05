"""Append-only, hash-chained audit log (docs/DATA_MODEL.md, docs/SECURITY.md section 4).

:func:`record_event` appends one event inside the caller's transaction, so the
event commits or rolls back together with the change it describes. Appends are
serialized with a transaction-scoped advisory lock: the next ``seq`` and
``prev_hash`` are read and written under that lock, so concurrent writers can
never fork the chain. The lock is released at commit or rollback.

:func:`verify_chain` streams every event in ``seq`` order and recomputes the
chain with :func:`faxfhir_core.audit_chain.find_chain_break`.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from faxfhir_core.audit_chain import (
    GENESIS_HASH,
    ChainBreak,
    ChainEvent,
    DetailValue,
    check_detail,
    compute_event_hash,
    find_chain_break,
    payload_hash,
)
from faxfhir_core.ids import uuid7
from faxfhir_platform.db.models import AuditEvent

AUDIT_LOCK_KEY = 0x4641_5846_4849_5201
"""Advisory lock id for audit appends (arbitrary constant, ASCII-ish 'FAXFHIR' plus 1)."""


def record_event(
    session: Session,
    *,
    actor: str,
    action: str,
    object_ref: str,
    payload: Mapping[str, Any] | None = None,
    detail: Mapping[str, DetailValue] | None = None,
    now: dt.datetime | None = None,
) -> AuditEvent:
    """Append one audit event in the current transaction and return it.

    ``payload`` is hashed and never stored (it may hold PHI). ``detail`` is stored
    and must use allow-listed keys with non-PHI scalar values.
    """
    stored_detail = check_detail(detail or {})
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": AUDIT_LOCK_KEY})
    last = session.execute(
        select(AuditEvent.seq, AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1)
    ).first()
    seq = 1 if last is None else last.seq + 1
    prev_hash = GENESIS_HASH if last is None else last.hash

    # Python datetimes and timestamptz both carry microseconds, so the value read
    # back by the verifier hashes identically.
    created_at = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    p_hash = payload_hash(payload or {})
    event = AuditEvent(
        id=uuid7(),
        seq=seq,
        actor=actor,
        action=action,
        object_ref=object_ref,
        detail=stored_detail,
        payload_hash=p_hash,
        prev_hash=prev_hash,
        hash=compute_event_hash(
            prev_hash=prev_hash,
            seq=seq,
            actor=actor,
            action=action,
            object_ref=object_ref,
            detail=stored_detail,
            payload_hash=p_hash,
            created_at=created_at,
        ),
        created_at=created_at,
    )
    session.add(event)
    session.flush()
    return event


@dataclass(frozen=True, slots=True)
class VerifyResult:
    checked: int
    broken_at: ChainBreak | None

    @property
    def ok(self) -> bool:
        return self.broken_at is None


def _to_chain_events(rows: Iterable[AuditEvent]) -> Iterator[ChainEvent]:
    for row in rows:
        yield ChainEvent(
            seq=row.seq,
            actor=row.actor,
            action=row.action,
            object_ref=row.object_ref,
            detail=row.detail,
            payload_hash=row.payload_hash,
            created_at=row.created_at,
            prev_hash=row.prev_hash,
            hash=row.hash,
        )


def verify_chain(session: Session, *, batch_size: int = 1000) -> VerifyResult:
    """Recompute the whole chain. Returns the number of events checked and the first break."""
    counted = 0

    def counting(events: Iterator[ChainEvent]) -> Iterator[ChainEvent]:
        nonlocal counted
        for event in events:
            counted += 1
            yield event

    # Stream with a server-side cursor; close it explicitly because the check
    # stops at the first break without draining the rows.
    result = session.execute(
        select(AuditEvent).order_by(AuditEvent.seq).execution_options(yield_per=batch_size)
    ).scalars()
    try:
        broken = find_chain_break(counting(_to_chain_events(result)))
    finally:
        result.close()
    return VerifyResult(checked=counted, broken_at=broken)


def object_ref(kind: str, ident: object) -> str:
    """Canonical object reference, for example ``inbound_document:<uuid>``."""
    return f"{kind}:{ident}"
