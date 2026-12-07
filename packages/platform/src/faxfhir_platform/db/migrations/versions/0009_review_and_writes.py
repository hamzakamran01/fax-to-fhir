"""Review decisions, reviewer edits and the FHIR write outbox (tasks 3.3 to 3.6).

``fhir_writes`` is the outbox: one row per approval, inserted in the same
transaction that moves the document to APPROVED, and drained by the worker's
relay. ``request`` holds the approval snapshot (reviewed values: PHI, never
logged); the bundle is rebuilt from it deterministically on every attempt.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None

WRITE_STATES = ("pending", "sending", "written", "failed")
REJECT_REASONS = (
    "not_a_referral",
    "duplicate",
    "wrong_recipient",
    "unreadable",
    "missing_information",
    "patient_declined",
    "other",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{v}'" for v in values))


def upgrade() -> None:
    op.add_column("inbound_documents", sa.Column("reviewed_by", sa.String(64)))
    op.add_column("inbound_documents", sa.Column("reviewed_at", sa.DateTime(timezone=True)))
    op.add_column("inbound_documents", sa.Column("reject_reason", sa.String(32)))
    op.create_check_constraint(
        op.f("ck_inbound_documents_reject_reason"),
        "inbound_documents",
        "reject_reason IS NULL OR " + _in("reject_reason", REJECT_REASONS),
    )

    op.create_table(
        "reviewer_edits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_no", sa.Integer, nullable=False),
        sa.Column("field_path", sa.String(64), nullable=False),
        sa.Column("before", postgresql.JSONB),
        sa.Column("after", postgresql.JSONB),
        sa.Column("editor", sa.String(64), nullable=False),
        sa.Column(
            "edited_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_reviewer_edits_document", "reviewer_edits", ["document_id", "segment_no", "edited_at"]
    )

    op.create_table(
        "fhir_writes",
        sa.Column("idempotency_key", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("approved_by", sa.String(64), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request", postgresql.JSONB, nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="8"),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("locked_by", sa.String(128)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("fhir_server", sa.String(32)),
        sa.Column("bundle_version", sa.String(16)),
        sa.Column("bundle_hash", sa.String(64)),
        sa.Column("binary_reference", sa.String(128)),
        sa.Column("resource_ids", postgresql.JSONB),
        sa.Column("created_count", sa.Integer),
        sa.Column("existing_count", sa.Integer),
        sa.Column("last_error", sa.String(128)),
        sa.Column("written_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(_in("state", WRITE_STATES), name=op.f("ck_fhir_writes_state")),
        sa.CheckConstraint(
            "state <> 'written' OR (resource_ids IS NOT NULL AND written_at IS NOT NULL)",
            name=op.f("ck_fhir_writes_written_complete"),
        ),
    )
    op.create_index(
        "ix_fhir_writes_due",
        "fhir_writes",
        ["next_attempt_at"],
        postgresql_where=sa.text("state IN ('pending', 'sending')"),
    )


def downgrade() -> None:
    op.drop_index("ix_fhir_writes_due", table_name="fhir_writes")
    op.drop_table("fhir_writes")
    op.drop_index("ix_reviewer_edits_document", table_name="reviewer_edits")
    op.drop_table("reviewer_edits")
    op.drop_constraint(
        op.f("ck_inbound_documents_reject_reason"), "inbound_documents", type_="check"
    )
    op.drop_column("inbound_documents", "reject_reason")
    op.drop_column("inbound_documents", "reviewed_at")
    op.drop_column("inbound_documents", "reviewed_by")
