"""Initial schema: documents, pages, jobs, audit events, settings flags.

Revision ID: 0001
Revises:
Create Date: 2026-12-05
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

DOCUMENT_STATES = (
    "RECEIVED",
    "PREPARED",
    "CLASSIFIED",
    "EXTRACTED",
    "VALIDATED",
    "READY_FOR_REVIEW",
    "NEEDS_ATTENTION",
    "APPROVED",
    "REJECTED",
    "WRITING",
    "WRITTEN",
    "WRITE_FAILED",
    "DEAD_LETTER",
)
SOURCES = ("upload", "webhook", "email", "simulator")
PRIORITIES = ("routine", "urgent", "stat")
JOB_STATES = ("queued", "running", "succeeded", "dead")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ts(name: str, *, nullable: bool = False, default_now: bool = True) -> sa.Column[Any]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.func.now() if default_now else None,
    )


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)

    op.create_table(
        "inbound_documents",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("source", sa.String(16), nullable=False),
        _ts("received_at"),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("page_count", sa.Integer),
        sa.Column("state", sa.String(32), nullable=False, server_default="RECEIVED"),
        sa.Column("state_version", sa.Integer, nullable=False, server_default="0"),
        sa.Column("priority", sa.String(16), nullable=False, server_default="routine"),
        _ts("sla_due_at", nullable=True, default_now=False),
        sa.Column("attention_reason", sa.String(64)),
        _ts("updated_at"),
        sa.CheckConstraint(_in("source", SOURCES), name="source"),
        sa.CheckConstraint(_in("state", DOCUMENT_STATES), name="state"),
        sa.CheckConstraint(_in("priority", PRIORITIES), name="priority"),
        sa.CheckConstraint("size_bytes > 0", name="size_positive"),
        sa.UniqueConstraint("sha256"),
    )
    op.create_index(
        "ix_inbound_documents_state_received_at", "inbound_documents", ["state", "received_at"]
    )

    op.create_table(
        "pages",
        sa.Column(
            "document_id",
            uuid,
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("page_no", sa.Integer, primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("image_key", sa.Text, nullable=False),
        sa.Column("thumb_key", sa.Text),
        sa.Column("quality_score", sa.Float),
        sa.Column("needs_refax", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("rotation_degrees", sa.Integer, nullable=False, server_default="0"),
        sa.Column("skew_degrees", sa.Float),
        sa.Column("doc_type", sa.String(32)),
        sa.Column("doc_type_confidence", sa.Float),
        sa.Column("ocr_key", sa.Text),
        _ts("created_at"),
        sa.CheckConstraint("page_no >= 1", name="page_no_positive"),
        sa.CheckConstraint(
            "quality_score IS NULL OR quality_score BETWEEN 0 AND 1", name="quality"
        ),
    )
    op.create_index("ix_pages_sha256", "pages", ["sha256"])

    op.create_table(
        "jobs",
        sa.Column("id", uuid, primary_key=True),
        sa.Column(
            "document_id",
            uuid,
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("stage_version", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="5"),
        _ts("run_after"),
        sa.Column("locked_by", sa.String(128)),
        _ts("locked_at", nullable=True, default_now=False),
        sa.Column("last_error", sa.String(128)),
        _ts("created_at"),
        _ts("updated_at"),
        _ts("finished_at", nullable=True, default_now=False),
        sa.UniqueConstraint("document_id", "stage", "stage_version"),
        sa.CheckConstraint(_in("state", JOB_STATES), name="state"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="attempts"),
    )
    op.create_index(
        "ix_jobs_claimable", "jobs", ["run_after"], postgresql_where=sa.text("state = 'queued'")
    )
    op.create_index(
        "ix_jobs_running_locked_at",
        "jobs",
        ["locked_at"],
        postgresql_where=sa.text("state = 'running'"),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("seq", sa.BigInteger, nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("object_ref", sa.String(128), nullable=False),
        sa.Column(
            "detail",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        _ts("created_at", default_now=False),
        sa.UniqueConstraint("seq"),
        sa.UniqueConstraint("hash"),
        sa.CheckConstraint("seq >= 1", name="seq_positive"),
    )
    op.create_index("ix_audit_events_object_ref", "audit_events", ["object_ref"])

    # Append-only: reject every UPDATE and DELETE row-wise, and TRUNCATE statement-wise.
    # The verifier (faxfhir-db verify-audit) still catches anyone who disables the trigger.
    op.execute(
        """
        CREATE FUNCTION audit_events_reject_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only (% rejected)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_no_update_delete
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_reject_change()
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_no_truncate
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION audit_events_reject_change()
        """
    )

    op.create_table(
        "settings_flags",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", postgresql.JSONB, nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
        _ts("updated_at"),
    )
    op.execute(
        "INSERT INTO settings_flags (key, value, updated_by) "
        "VALUES ('writes_paused', 'false'::jsonb, 'system:migration')"
    )


def downgrade() -> None:
    op.drop_table("settings_flags")
    op.execute("DROP TABLE audit_events")  # triggers go with the table
    op.execute("DROP FUNCTION audit_events_reject_change()")
    op.drop_table("jobs")
    op.drop_table("pages")
    op.drop_table("inbound_documents")
