"""Document state transitions with optimistic locking and an audit event.

Every state change goes through :func:`transition`. It checks the transition
against :mod:`faxfhir_core.state`, bumps ``state_version`` with a compare-and-set
(``WHERE state = :current AND state_version = :version``) so two concurrent
writers cannot both succeed, and appends an audit event in the same transaction.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from faxfhir_core.state import DocumentState, is_allowed_transition
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import InboundDocument


class IllegalTransitionError(ValueError):
    """The state machine does not allow this transition."""


class StaleStateError(RuntimeError):
    """The document changed since it was read (another writer won the race)."""


def transition(
    session: Session,
    *,
    document_id: uuid.UUID,
    current: DocumentState,
    target: DocumentState,
    expected_version: int,
    actor: str,
    reason_code: str | None = None,
) -> int:
    """Move a document from ``current`` to ``target``. Returns the new ``state_version``.

    ``reason_code`` is a machine-readable code (for example ``needs_refax``),
    stored as ``attention_reason`` for NEEDS_ATTENTION and recorded in the audit
    detail. It must never be free text.
    """
    if not is_allowed_transition(current, target):
        raise IllegalTransitionError(f"{current.value} -> {target.value} is not allowed")

    values: dict[str, object] = {
        "state": target.value,
        "state_version": InboundDocument.state_version + 1,
        "updated_at": func.now(),
    }
    if target is DocumentState.NEEDS_ATTENTION:
        values["attention_reason"] = reason_code
    new_version = session.execute(
        update(InboundDocument)
        .where(
            InboundDocument.id == document_id,
            InboundDocument.state == current.value,
            InboundDocument.state_version == expected_version,
        )
        .values(**values)
        .returning(InboundDocument.state_version)
    ).scalar_one_or_none()
    if new_version is None:
        raise StaleStateError("document state changed concurrently")

    detail: dict[str, str | int | bool | None] = {
        "from_state": current.value,
        "to_state": target.value,
    }
    if reason_code is not None:
        detail["reason_code"] = reason_code
    record_event(
        session,
        actor=actor,
        action="document.state_changed",
        object_ref=object_ref("inbound_document", document_id),
        detail=detail,
    )
    return int(new_version)
