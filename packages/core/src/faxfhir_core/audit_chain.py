"""Hash-chain rules for the append-only audit log (docs/DATA_MODEL.md).

This module is pure: it defines how an event is hashed and how a chain is
checked. Storage (the ``audit_events`` table, its insert-only trigger and the
lock that serializes appends) lives in ``faxfhir_platform.audit``.

Each event commits to its predecessor::

    hash = sha256(canonical_json([prev_hash, seq, actor, action, object_ref,
                                  detail, payload_hash, created_at]))

* The fields are encoded as one canonical JSON array, so no field boundary is
  ambiguous (plain string concatenation would let ``"ab" + "c"`` collide with
  ``"a" + "bc"``).
* ``payload_hash`` commits to the full event payload, which is **not stored**:
  payloads may carry PHI (for example a reviewer edit), so the table keeps only
  the hash. Whoever holds the payload can prove it matches.
* ``detail`` is a small stored mapping of non-PHI facts (states, stage names,
  counts). Its keys are allow-listed so a value can never slip in by accident.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

GENESIS_HASH = "0" * 64
"""``prev_hash`` of the first event in a chain."""

DetailValue = str | int | bool | None

ALLOWED_DETAIL_KEYS: frozenset[str] = frozenset(
    {
        "from_state",
        "to_state",
        "stage",
        "stage_version",
        "job_id",
        "attempt",
        "page_count",
        "source",
        "reason_code",
        "error_class",
        "flag",
        "count",
        "duplicate",
        "idempotency_key",
        "schema_version",
        "prompt_version",
        "role",
        "assignee",
        "field",
        "segment_no",
        "resource_count",
        "fhir_server",
        "items",
        "outcome",
        "linked_document",
        "linked_segment_no",
    }
)
"""Keys that may appear in a stored ``detail``. Values must be ids, enums or counts, never PHI."""


class AuditDetailError(ValueError):
    """Raised when an audit ``detail`` has a key outside :data:`ALLOWED_DETAIL_KEYS`."""


def canonical_json(value: Any) -> str:
    """Deterministic JSON: sorted keys, no whitespace, UTF-8 kept as is."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def payload_hash(payload: Mapping[str, Any]) -> str:
    """Hash of an event payload. The payload itself is never stored."""
    return sha256_hex(canonical_json(payload))


def check_detail(detail: Mapping[str, DetailValue]) -> dict[str, DetailValue]:
    """Validate and copy a ``detail`` mapping."""
    unknown = sorted(set(detail) - ALLOWED_DETAIL_KEYS)
    if unknown:
        raise AuditDetailError(f"audit detail keys not allowed: {unknown}")
    for key, value in detail.items():
        if not isinstance(value, str | int | bool) and value is not None:
            raise AuditDetailError(f"audit detail value for {key!r} must be a scalar")
    return dict(detail)


def format_timestamp(value: dt.datetime) -> str:
    """UTC, microsecond precision, fixed format. Postgres timestamptz keeps microseconds."""
    if value.tzinfo is None:
        raise ValueError("audit timestamps must be timezone-aware")
    return value.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True, slots=True)
class ChainEvent:
    """The hashed fields of one audit event, as stored."""

    seq: int
    actor: str
    action: str
    object_ref: str
    payload_hash: str
    created_at: dt.datetime
    prev_hash: str
    hash: str
    detail: Mapping[str, DetailValue] = field(default_factory=dict)


def compute_event_hash(
    *,
    prev_hash: str,
    seq: int,
    actor: str,
    action: str,
    object_ref: str,
    detail: Mapping[str, DetailValue],
    payload_hash: str,
    created_at: dt.datetime,
) -> str:
    fields: list[Any] = [
        prev_hash,
        seq,
        actor,
        action,
        object_ref,
        dict(detail),
        payload_hash,
        format_timestamp(created_at),
    ]
    return sha256_hex(canonical_json(fields))


@dataclass(frozen=True, slots=True)
class ChainBreak:
    """First place where a chain fails verification."""

    seq: int
    reason: str
    """One of ``seq_gap``, ``prev_hash_mismatch``, ``hash_mismatch``."""


def find_chain_break(events: Iterable[ChainEvent]) -> ChainBreak | None:
    """Return the first break in ``events`` (ordered by seq), or None if the chain is intact.

    Detects edited fields (hash mismatch), deleted or reordered rows (seq gap or
    prev_hash mismatch) and rows inserted out of band (prev_hash mismatch).
    """
    expected_prev = GENESIS_HASH
    expected_seq = 1
    for event in events:
        if event.seq != expected_seq:
            return ChainBreak(seq=event.seq, reason="seq_gap")
        if event.prev_hash != expected_prev:
            return ChainBreak(seq=event.seq, reason="prev_hash_mismatch")
        recomputed = compute_event_hash(
            prev_hash=event.prev_hash,
            seq=event.seq,
            actor=event.actor,
            action=event.action,
            object_ref=event.object_ref,
            detail=event.detail,
            payload_hash=event.payload_hash,
            created_at=event.created_at,
        )
        if recomputed != event.hash:
            return ChainBreak(seq=event.seq, reason="hash_mismatch")
        expected_prev = event.hash
        expected_seq += 1
    return None
