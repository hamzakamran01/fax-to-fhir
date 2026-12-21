"""Delete what a finished document no longer needs (docs/SECURITY.md, ADR 0031).

A document is finished when it is written to the EHR or rejected. After
``working_days`` its working copies go: page images, thumbnails, OCR text, extracted and
edited values, match candidates, approval snapshots and the text of letters and messages.
What stays is what proves the history without patient data: the document row (id, hash,
states, times), counts, FHIR ids and the audit chain.

The original fax follows the same rule for a rejected document. For a written one the EHR
links to it, so it stays until ``original_days`` says otherwise.

Files are deleted before the rows that name them. If the worker dies in between, the next
sweep finds the document again and finishes: deleting a missing file is not an error.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, delete, exists, not_, or_, select, text, update
from sqlalchemy.orm import Session, aliased, sessionmaker

from faxfhir_core.providers import ObjectStore
from faxfhir_core.state import TERMINAL_STATES, DocumentState
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import (
    Extraction,
    FhirWrite,
    InboundDocument,
    OutreachRequest,
    Page,
    PatientConfirmation,
    PatientMatch,
    PriorAuthDetermination,
    ReviewerEdit,
)

log = logging.getLogger("faxfhir.retention")

ACTOR = "system:retention"
PAGE_FILES_LOCK_KEY = 0x4641_5846_4849_5202
"""Advisory lock id (the audit lock uses the number before it)."""
_OPEN = ("pending", "sending")


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    working_days: int
    """Days after a document was finished until its working copies are deleted."""
    original_days: int | None = None
    """The same for the original fax of a written document. None keeps it."""


def _days(env: Mapping[str, str], name: str) -> int | None:
    raw = env.get(name, "").strip()
    if not raw:
        return None
    days = int(raw)
    if days < 1:
        raise ValueError(f"{name} must be at least 1 day, or empty to keep everything")
    return days


def policy_from_env(env: Mapping[str, str]) -> RetentionPolicy | None:
    """``None`` when ``FAXFHIR_RETENTION_DAYS`` is not set: nothing is ever deleted."""
    working = _days(env, "FAXFHIR_RETENTION_DAYS")
    original = _days(env, "FAXFHIR_RETENTION_ORIGINAL_DAYS")
    if working is None:
        if original is not None:
            raise ValueError("FAXFHIR_RETENTION_ORIGINAL_DAYS needs FAXFHIR_RETENTION_DAYS")
        return None
    if original is not None and original < working:
        raise ValueError("the original cannot be deleted before the working copies")
    return RetentionPolicy(working, original)


def lock_page_files(session: Session, *, exclusive: bool) -> None:
    """Keep a sweep from deleting a page file that another fax is about to share.

    Page files are named by their content. The prepare stage takes the shared lock before
    it looks whether a file exists, and holds it until its page rows are committed; the
    sweep takes the exclusive one. Released at the end of the transaction.
    """
    name = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
    session.execute(text(f"SELECT {name}(:key)"), {"key": PAGE_FILES_LOCK_KEY})


def _due(policy: RetentionPolicy, now: dt.datetime) -> ColumnElement[bool]:
    """Finished, old enough, something left to delete, and nothing still waiting to be sent."""
    doc = InboundDocument

    def older_than(days: int) -> ColumnElement[bool]:
        return doc.updated_at < now - dt.timedelta(days=days)

    due = and_(doc.purged_at.is_(None), older_than(policy.working_days))
    if policy.original_days is not None:
        due = or_(due, and_(doc.original_purged_at.is_(None), older_than(policy.original_days)))
    waiting = or_(
        *(
            exists().where(outbox.document_id == doc.id, outbox.state.in_(_OPEN))
            for outbox in (FhirWrite, OutreachRequest, PatientConfirmation)
        )
    )
    return and_(doc.state.in_([s.value for s in TERMINAL_STATES]), due, not_(waiting))


def due_documents(
    session: Session, policy: RetentionPolicy, *, now: dt.datetime, limit: int = 50
) -> list[uuid.UUID]:
    """Documents to purge, oldest first."""
    doc = InboundDocument
    stmt = select(doc.id).where(_due(policy, now)).order_by(doc.updated_at).limit(limit)
    return list(session.execute(stmt).scalars())


def _delete_page_files(session: Session, store: ObjectStore, document_id: uuid.UUID) -> int:
    """Two documents with an identical page share its files: those stay for the other one."""
    lock_page_files(session, exclusive=True)
    other = aliased(Page)
    shared = exists().where(other.sha256 == Page.sha256, other.document_id != document_id)
    keys: set[str] = set()
    for page in session.execute(
        select(Page).where(Page.document_id == document_id, not_(shared))
    ).scalars():
        keys.update(k for k in (page.image_key, page.thumb_key, page.ocr_key) if k is not None)
    for key in keys:
        store.delete(key=key)
    return len(keys)


def _delete_values(session: Session, document_id: uuid.UUID) -> None:
    for table in (Page, Extraction, PatientMatch, ReviewerEdit, PriorAuthDetermination):
        session.execute(delete(table).where(table.document_id == document_id))
    # These rows prove what was sent and when. Only their content goes.
    for outbox in (FhirWrite, OutreachRequest):
        session.execute(update(outbox).where(outbox.document_id == document_id).values(request={}))
    sms = PatientConfirmation
    session.execute(update(sms).where(sms.document_id == document_id).values(message=""))
    # An opt-out has to outlive the rest: that number must never be texted again.
    session.execute(
        update(sms)
        .where(sms.document_id == document_id, sms.reply.is_distinct_from("opted_out"))
        .values(phone_e164="")
    )


def purge_document(
    session: Session,
    store: ObjectStore,
    document_id: uuid.UUID,
    policy: RetentionPolicy,
    *,
    now: dt.datetime,
) -> bool:
    """Delete what the policy no longer keeps of one document. False if nothing is due."""
    doc = session.execute(
        select(InboundDocument)
        .where(InboundDocument.id == document_id, _due(policy, now))
        .with_for_update()
    ).scalar_one_or_none()
    if doc is None:
        return False
    files = 0
    if doc.purged_at is None:
        files += _delete_page_files(session, store, document_id)
        _delete_values(session, document_id)
        doc.purged_at = now
    past_original = policy.original_days is not None and (
        doc.updated_at < now - dt.timedelta(days=policy.original_days)
    )
    if doc.original_purged_at is None and (
        past_original or doc.state == DocumentState.REJECTED.value
    ):
        store.delete(key=doc.storage_key)
        files += 1
        doc.original_purged_at = now
    record_event(
        session,
        actor=ACTOR,
        action="document.purged",
        object_ref=object_ref("inbound_document", document_id),
        detail={"count": files},
        now=now,
    )
    return True


@dataclass(slots=True)
class RetentionSweep:
    """Purges due documents, one transaction each, at most once per ``every_seconds``."""

    session_factory: sessionmaker[Session]
    store: ObjectStore
    policy: RetentionPolicy
    every_seconds: float = 3600.0
    _next: float = 0.0

    def run_if_due(self) -> int:
        if time.monotonic() < self._next:
            return 0
        self._next = time.monotonic() + self.every_seconds
        return self.run()

    def run(self) -> int:
        """Purge one batch. A document that fails is skipped and tried again next time."""
        now = dt.datetime.now(dt.UTC)
        with session_scope(self.session_factory) as session:
            due = due_documents(session, self.policy, now=now)
        purged = 0
        for document_id in due:
            try:
                with session_scope(self.session_factory) as session:
                    purged += purge_document(session, self.store, document_id, self.policy, now=now)
            except Exception as exc:
                log.warning(
                    "document not purged",
                    extra={"document_id": str(document_id), "error_class": type(exc).__name__},
                )
        if purged:
            log.info("documents purged", extra={"count": purged})
        return purged
