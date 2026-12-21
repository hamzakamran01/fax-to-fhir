"""SQLAlchemy 2 models for the application database (docs/DATA_MODEL.md).

The Alembic migrations are the source of truth for the schema; these models
mirror them for typed queries. ``tests/integration/test_migrations.py`` fails if
the two drift apart.

Columns that may hold PHI are named plainly (``value``, ``before``) and are never
logged; nothing in this module formats a row into a string.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from faxfhir_core.ids import uuid7
from faxfhir_core.rbac import Role
from faxfhir_core.review import RejectReason
from faxfhir_core.schemas import Priority
from faxfhir_core.state import DocumentState

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

DOCUMENT_SOURCES = ("upload", "webhook", "email", "simulator")
JOB_STATES = ("queued", "running", "succeeded", "dead")
MATCH_DECISIONS = ("existing", "possible_duplicate", "new", "insufficient_data")
STAFF_ROLES = tuple(r.value for r in Role)
WRITE_STATES = ("pending", "sending", "written", "failed")
STAGE_RUN_OUTCOMES = ("succeeded", "retry_scheduled", "dead", "lease_lost")
REJECT_REASONS = tuple(r.value for r in RejectReason)
PRIOR_AUTH_OUTCOMES = ("approved", "partially_approved", "denied", "pended")
CONFIRMATION_STATES = ("pending", "sending", "sent", "failed", "unknown")
CONFIRMATION_REPLIES = ("confirmed", "wrong_number", "opted_out", "other")


def _in(column: str, values: tuple[str, ...] | list[str]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)


def _now() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InboundDocument(Base):
    __tablename__ = "inbound_documents"
    __table_args__ = (
        CheckConstraint(_in("source", DOCUMENT_SOURCES), name="source"),
        CheckConstraint(_in("state", [s.value for s in DocumentState]), name="state"),
        CheckConstraint(_in("priority", [p.value for p in Priority]), name="priority"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint(
            "(assigned_to IS NULL) = (assigned_at IS NULL)", name="assignment_complete"
        ),
        CheckConstraint(
            "reject_reason IS NULL OR " + _in("reject_reason", REJECT_REASONS), name="reject_reason"
        ),
        Index("ix_inbound_documents_state_received_at", "state", "received_at"),
        Index(
            "ix_inbound_documents_queue",
            "state",
            "sla_due_at",
            postgresql_where=text("state IN ('READY_FOR_REVIEW', 'NEEDS_ATTENTION')"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    received_at: Mapped[dt.datetime] = _now()
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=DocumentState.RECEIVED.value
    )
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    priority: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=Priority.ROUTINE.value
    )
    sla_due_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    attention_reason: Mapped[str | None] = mapped_column(String(64))
    """Reason code for NEEDS_ATTENTION (for example ``needs_refax``). Never free text."""
    routing: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """Latest routing decision (F6): reason codes, thresholds version, field flags. No values."""
    assigned_to: Mapped[str | None] = mapped_column(String(64))
    """Practitioner id of the reviewer working on it (review queue, task 3.2)."""
    assigned_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    """Practitioner id who approved or rejected the document."""
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reject_reason: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[dt.datetime] = _now()
    purged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    """When retention deleted the page images, OCR text and values (ADR 0031)."""
    original_purged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    """When retention deleted the original fax."""


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        CheckConstraint("page_no >= 1", name="page_no_positive"),
        CheckConstraint("quality_score IS NULL OR quality_score BETWEEN 0 AND 1", name="quality"),
        CheckConstraint("segment_no IS NULL OR segment_no >= 1", name="segment_no_positive"),
        Index("ix_pages_sha256", "sha256"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        primary_key=True,
    )
    page_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    image_key: Mapped[str] = mapped_column(Text, nullable=False)
    thumb_key: Mapped[str | None] = mapped_column(Text)
    quality_score: Mapped[float | None] = mapped_column(Float)
    needs_refax: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    rotation_degrees: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    skew_degrees: Mapped[float | None] = mapped_column(Float)
    doc_type: Mapped[str | None] = mapped_column(String(32))
    doc_type_confidence: Mapped[float | None] = mapped_column(Float)
    ocr_key: Mapped[str | None] = mapped_column(Text)
    segment_no: Mapped[int | None] = mapped_column(Integer)
    """Logical document within a packet (F3). None for cover sheets and junk."""
    created_at: Mapped[dt.datetime] = _now()


class Extraction(Base):
    """Extraction result for one referral segment (F4). ``result`` holds PHI: never log it."""

    __tablename__ = "extractions"
    __table_args__ = (CheckConstraint("segment_no >= 1", name="extraction_segment_positive"),)

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        primary_key=True,
    )
    segment_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    prompt_id: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    """Per-field outcome counts of the evidence checks (no values)."""
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """Validator checks and OCR agreement per field (F5). Holds normalized PHI."""
    second_read: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    """Verdict per identifier of the independent second read (ADR 0024). Holds PHI."""
    created_at: Mapped[dt.datetime] = _now()


class PatientMatch(Base):
    """Patient match for one extraction segment (F7). FHIR ids and similarities only."""

    __tablename__ = "patient_matches"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "segment_no"],
            ["extractions.document_id", "extractions.segment_no"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("decision", MATCH_DECISIONS), name="patient_match_decision"),
        CheckConstraint(
            "decision <> 'existing' OR best_fhir_id IS NOT NULL",
            name="patient_match_existing_has_id",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    segment_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    matcher_version: Mapped[str] = mapped_column(String(16), nullable=False)
    fhir_server: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    best_fhir_id: Mapped[str | None] = mapped_column(String(64))
    best_score: Mapped[float | None] = mapped_column(Float)
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    """Every scored candidate, best first: ``{"fhir_id", "score", "features"}``."""
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    query_count: Mapped[int] = mapped_column(Integer, nullable=False)
    search_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[dt.datetime] = _now()


class StaffRole(Base):
    """Role of one staff member. Identity is the Medplum ``Practitioner`` id."""

    __tablename__ = "staff_roles"
    __table_args__ = (CheckConstraint(_in("role", STAFF_ROLES), name="staff_role"),)

    practitioner_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    granted_by: Mapped[str] = mapped_column(String(128), nullable=False)
    granted_at: Mapped[dt.datetime] = _now()


class ReviewerEdit(Base):
    """One reviewer change to one field. ``before`` and ``after`` are PHI: never logged."""

    __tablename__ = "reviewer_edits"
    __table_args__ = (
        Index("ix_reviewer_edits_document", "document_id", "segment_no", "edited_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    field_path: Mapped[str] = mapped_column(String(64), nullable=False)
    before: Mapped[Any] = mapped_column(JSONB, nullable=True)
    after: Mapped[Any] = mapped_column(JSONB, nullable=True)
    editor: Mapped[str] = mapped_column(String(64), nullable=False)
    edited_at: Mapped[dt.datetime] = _now()


class FhirWrite(Base):
    """Outbox row: one approval waiting to be (or already) written to the FHIR server."""

    __tablename__ = "fhir_writes"
    __table_args__ = (
        CheckConstraint(_in("state", WRITE_STATES), name="state"),
        CheckConstraint(
            "state <> 'written' OR (resource_ids IS NOT NULL AND written_at IS NOT NULL)",
            name="written_complete",
        ),
        Index(
            "ix_fhir_writes_due",
            "next_attempt_at",
            postgresql_where=text("state IN ('pending', 'sending')"),
        ),
    )

    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    """Approval snapshot (reviewed values per segment, patient choices). PHI."""
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="8")
    next_attempt_at: Mapped[dt.datetime] = _now()
    locked_by: Mapped[str | None] = mapped_column(String(128))
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    fhir_server: Mapped[str | None] = mapped_column(String(32))
    bundle_version: Mapped[str | None] = mapped_column(String(16))
    bundle_hash: Mapped[str | None] = mapped_column(String(64))
    resource_ids: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    created_count: Mapped[int | None] = mapped_column(Integer)
    existing_count: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(String(128))
    written_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = _now()


class OutreachRequest(Base):
    """Outbox row: an approved missing-information request (F13) and its FHIR write.

    ``request`` (reviewed values and the approved letter) is PHI and never logged;
    ``items`` are rule codes. Staff fax the letter themselves and record ``sent_at``.
    """

    __tablename__ = "outreach_requests"
    __table_args__ = (
        CheckConstraint(_in("state", WRITE_STATES), name="state"),
        CheckConstraint(
            "state <> 'written' OR (resource_ids IS NOT NULL AND written_at IS NOT NULL)",
            name="written_complete",
        ),
        CheckConstraint("sent_at IS NULL OR sent_by IS NOT NULL", name="sent_by"),
        CheckConstraint("segment_no >= 1", name="segment_no"),
        Index("ix_outreach_requests_document_id", "document_id"),
        Index(
            "ix_outreach_requests_due",
            "next_attempt_at",
            postgresql_where=text("state IN ('pending', 'sending')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    items: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    rules_version: Mapped[str] = mapped_column(String(8), nullable=False)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="8")
    next_attempt_at: Mapped[dt.datetime] = _now()
    locked_by: Mapped[str | None] = mapped_column(String(128))
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    fhir_server: Mapped[str | None] = mapped_column(String(32))
    bundle_version: Mapped[str | None] = mapped_column(String(16))
    bundle_hash: Mapped[str | None] = mapped_column(String(64))
    resource_ids: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    last_error: Mapped[str | None] = mapped_column(String(128))
    written_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    sent_by: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = _now()


class PriorAuthDetermination(Base):
    """A payer determination fax segment, parsed from OCR (F18), and its staff link.

    ``result`` (member name and id, with evidence) is PHI and never logged;
    ``outcome`` repeats the outcome code for queries. Only staff set the link.
    """

    __tablename__ = "prior_auth_determinations"
    __table_args__ = (
        CheckConstraint(
            "outcome IS NULL OR " + _in("outcome", PRIOR_AUTH_OUTCOMES), name="outcome"
        ),
        CheckConstraint("segment_no >= 1", name="segment_no"),
        CheckConstraint(
            "(linked_document_id IS NULL) = (linked_segment_no IS NULL)"
            " AND (linked_document_id IS NULL) = (linked_by IS NULL)"
            " AND (linked_document_id IS NULL) = (linked_at IS NULL)",
            name="link_complete",
        ),
        CheckConstraint(
            "linked_document_id IS NULL OR linked_document_id <> document_id",
            name="not_self",
        ),
        Index(
            "ix_prior_auth_determinations_linked",
            "linked_document_id",
            "linked_segment_no",
            postgresql_where=text("linked_document_id IS NOT NULL"),
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        primary_key=True,
    )
    segment_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    parser_version: Mapped[str] = mapped_column(String(8), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(24))
    linked_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inbound_documents.id", ondelete="SET NULL")
    )
    linked_segment_no: Mapped[int | None] = mapped_column(Integer)
    linked_by: Mapped[str | None] = mapped_column(String(64))
    linked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = _now()


class PatientConfirmation(Base):
    """Outbox row: a staff-approved SMS to the patient (F19), sent at most once.

    ``phone_e164`` and ``message`` are stored, never logged. ``unknown`` means
    the send may or may not have happened; a person resolves it (ADR 0022).
    """

    __tablename__ = "patient_confirmations"
    __table_args__ = (
        CheckConstraint(_in("state", CONFIRMATION_STATES), name="state"),
        CheckConstraint("reply IS NULL OR " + _in("reply", CONFIRMATION_REPLIES), name="reply"),
        CheckConstraint("(reply IS NULL) = (replied_at IS NULL)", name="reply_complete"),
        CheckConstraint("state <> 'sent' OR sent_at IS NOT NULL", name="sent_complete"),
        CheckConstraint("segment_no >= 1", name="segment_no"),
        Index("ix_patient_confirmations_document_id", "document_id"),
        Index("ix_patient_confirmations_phone", "phone_e164", "sent_at"),
        Index(
            "ix_patient_confirmations_due",
            "next_attempt_at",
            postgresql_where=text("state IN ('pending', 'sending')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    phone_e164: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    template_version: Mapped[str] = mapped_column(String(8), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    next_attempt_at: Mapped[dt.datetime] = _now()
    locked_by: Mapped[str | None] = mapped_column(String(128))
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str | None] = mapped_column(String(32))
    provider_message_id: Mapped[str | None] = mapped_column(String(64))
    last_error: Mapped[str | None] = mapped_column(String(128))
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(String(64))
    reply: Mapped[str | None] = mapped_column(String(16))
    replied_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = _now()


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("document_id", "stage", "stage_version"),
        CheckConstraint(_in("state", JOB_STATES), name="state"),
        CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="attempts"),
        # Claim path: queued jobs that are due, and running jobs whose lease may have expired.
        Index(
            "ix_jobs_claimable",
            "run_after",
            postgresql_where=text("state = 'queued'"),
        ),
        Index("ix_jobs_running_locked_at", "locked_at", postgresql_where=text("state = 'running'")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    stage_version: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    run_after: Mapped[dt.datetime] = _now()
    locked_by: Mapped[str | None] = mapped_column(String(128))
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(128))
    """Exception class name only. Messages can embed values, so they are never stored."""
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = _now()
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class StageRun(Base):
    """One attempt of one pipeline stage: duration, model and OCR usage, cost (F12).

    Ids, counts, durations and money only; never PHI. Written with the job's outcome.
    """

    __tablename__ = "stage_runs"
    __table_args__ = (
        CheckConstraint(_in("outcome", STAGE_RUN_OUTCOMES), name="outcome"),
        CheckConstraint("duration_ms >= 0", name="duration"),
        Index("ix_stage_runs_document_id", "document_id"),
        Index("ix_stage_runs_stage_started_at", "stage", "started_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    stage_version: Mapped[str] = mapped_column(String(16), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    error_class: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    model_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default="0"
    )
    ocr_pages: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ocr_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default="0"
    )


class AuditEvent(Base):
    """Append-only, hash-chained. A trigger rejects UPDATE, DELETE and TRUNCATE."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("seq >= 1", name="seq_positive"),
        Index("ix_audit_events_object_ref", "object_ref"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    object_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SettingsFlag(Base):
    __tablename__ = "settings_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    updated_at: Mapped[dt.datetime] = _now()
