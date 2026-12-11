"""Missing-information outreach (task 4.1): approved requests and their FHIR write.

``outreach_requests`` is a second outbox, drained by the worker's outreach relay.
A document can have several requests (one per segment and round of follow-up).
``request`` holds the snapshot the bundle is rebuilt from: the reviewed values
and the approved letter (PHI, never logged). ``items`` are rule codes, not PHI.
``sent_at`` records that staff faxed the letter; the system never sends it.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None

WRITE_STATES = ("pending", "sending", "written", "failed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{v}'" for v in values))


def upgrade() -> None:
    now = sa.func.now()
    op.create_table(
        "outreach_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_no", sa.Integer, nullable=False),
        sa.Column("items", postgresql.JSONB, nullable=False),
        sa.Column("rules_version", sa.String(8), nullable=False),
        sa.Column("request", postgresql.JSONB, nullable=False),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="8"),
        sa.Column(
            "next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=now
        ),
        sa.Column("locked_by", sa.String(128)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("fhir_server", sa.String(32)),
        sa.Column("bundle_version", sa.String(16)),
        sa.Column("bundle_hash", sa.String(64)),
        sa.Column("resource_ids", postgresql.JSONB),
        sa.Column("last_error", sa.String(128)),
        sa.Column("written_at", sa.DateTime(timezone=True)),
        sa.Column("sent_by", sa.String(64)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint(_in("state", WRITE_STATES), name=op.f("ck_outreach_requests_state")),
        sa.CheckConstraint(
            "state <> 'written' OR (resource_ids IS NOT NULL AND written_at IS NOT NULL)",
            name=op.f("ck_outreach_requests_written_complete"),
        ),
        sa.CheckConstraint(
            "sent_at IS NULL OR sent_by IS NOT NULL", name=op.f("ck_outreach_requests_sent_by")
        ),
        sa.CheckConstraint("segment_no >= 1", name=op.f("ck_outreach_requests_segment_no")),
    )
    op.create_index("ix_outreach_requests_document_id", "outreach_requests", ["document_id"])
    op.create_index(
        "ix_outreach_requests_due",
        "outreach_requests",
        ["next_attempt_at"],
        postgresql_where=sa.text("state IN ('pending', 'sending')"),
    )


def downgrade() -> None:
    op.drop_index("ix_outreach_requests_due", table_name="outreach_requests")
    op.drop_index("ix_outreach_requests_document_id", table_name="outreach_requests")
    op.drop_table("outreach_requests")
