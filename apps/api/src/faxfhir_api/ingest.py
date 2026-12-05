"""Ingest service (PRD F1): turn received bytes into a RECEIVED document.

Order of operations, and why:

1. **Validate** size and magic bytes. Nothing is parsed here; page counting and
   rendering happen in the prepare stage, inside the worker.
2. **Hash** the file. If a document with that SHA-256 exists, return it as a
   duplicate. No storage write, no new job (docs/adr/0007, layer 1).
3. **Store** the original under its content-addressed key *before* the database
   transaction. If the transaction then fails, an orphan object remains; that is
   harmless (same key next time) and far better than a document row pointing at
   a missing object.
4. **One transaction**: insert the document (``ON CONFLICT (sha256) DO NOTHING``
   settles concurrent identical uploads), enqueue the ``prepare`` job, append
   the ``document.received`` audit event.
"""

from __future__ import annotations

import email
import email.policy
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.ids import uuid7
from faxfhir_core.ingest import MAX_UPLOAD_BYTES, sha256_hex, sniff_content_type
from faxfhir_core.providers import ObjectStore
from faxfhir_core.storage_keys import original_key
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import DOCUMENT_SOURCES, InboundDocument
from faxfhir_platform.queue import enqueue

PREPARE_STAGE = "prepare"
PREPARE_STAGE_VERSION = "1"


class RejectReason(StrEnum):
    EMPTY = "empty"
    TOO_LARGE = "too_large"
    UNSUPPORTED_TYPE = "unsupported_type"
    NO_ATTACHMENTS = "no_attachments"


class IngestRejectedError(ValueError):
    def __init__(self, reason: RejectReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class IngestResult:
    document_id: uuid.UUID
    duplicate: bool
    sha256: str


def ingest_bytes(
    *,
    session_factory: sessionmaker[Session],
    store: ObjectStore,
    data: bytes,
    source: str,
    actor: str,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> IngestResult:
    """Ingest one file. Raises :class:`IngestRejectedError` for invalid input."""
    if source not in DOCUMENT_SOURCES:
        raise ValueError(f"unknown source {source!r}")
    if not data:
        raise IngestRejectedError(RejectReason.EMPTY)
    if len(data) > max_bytes:
        raise IngestRejectedError(RejectReason.TOO_LARGE)
    content_type = sniff_content_type(data)
    if content_type is None:
        raise IngestRejectedError(RejectReason.UNSUPPORTED_TYPE)

    digest = sha256_hex(data)
    with session_scope(session_factory) as session:
        existing = _find(session, digest)
    if existing is not None:
        return IngestResult(document_id=existing, duplicate=True, sha256=digest)

    key = original_key(digest, content_type)
    if not store.exists(key=key):
        store.put(key=key, data=data, content_type=content_type)

    with session_scope(session_factory) as session:
        new_id = session.execute(
            insert(InboundDocument)
            .values(
                id=uuid7(),
                source=source,
                sha256=digest,
                storage_key=key,
                content_type=content_type,
                size_bytes=len(data),
            )
            .on_conflict_do_nothing(index_elements=["sha256"])
            .returning(InboundDocument.id)
        ).scalar_one_or_none()
        if new_id is None:  # lost a race with an identical concurrent upload
            winner = _find(session, digest)
            assert winner is not None  # noqa: S101  (the conflicting row exists)
            return IngestResult(document_id=winner, duplicate=True, sha256=digest)

        enqueue(
            session,
            document_id=new_id,
            stage=PREPARE_STAGE,
            stage_version=PREPARE_STAGE_VERSION,
        )
        record_event(
            session,
            actor=actor,
            action="document.received",
            object_ref=object_ref("inbound_document", new_id),
            payload={"sha256": digest, "size_bytes": len(data), "content_type": content_type},
            detail={"source": source, "to_state": "RECEIVED"},
        )
    return IngestResult(document_id=new_id, duplicate=False, sha256=digest)


def _find(session: Session, digest: str) -> uuid.UUID | None:
    return session.execute(
        select(InboundDocument.id).where(InboundDocument.sha256 == digest)
    ).scalar_one_or_none()


def extract_email_attachments(raw: bytes, *, max_attachments: int = 10) -> list[bytes]:
    """Return PDF and TIFF attachments of an RFC 822 message (email-to-PDF stub).

    Acceptance is by magic bytes, not by declared type or file name. Inline
    bodies are ignored: a referral arrives as an attached document.
    """
    message = email.message_from_bytes(raw, policy=email.policy.default)
    if not isinstance(message, EmailMessage):  # pragma: no cover  (policy.default guarantees it)
        return []
    found: list[bytes] = []
    for part in message.iter_attachments():
        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes) and sniff_content_type(payload) is not None:
            found.append(payload)
            if len(found) >= max_attachments:
                break
    return found
