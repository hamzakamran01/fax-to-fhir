"""Patient confirmations (task 5.3): staff-approved SMS to the patient, at most once.

``patient_confirmations`` is an outbox drained by the worker's confirmation
relay. Unlike the FHIR outboxes it is at most once: an SMS cannot be recalled
and providers have no idempotency key, so a send with an unknown outcome
(timeout, crash) is parked as ``unknown`` for a person to check, never resent.
``phone_e164`` and ``message`` are stored for the send and never logged; the
message itself holds no patient data (template in faxfhir_core.confirmation).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | None = None
depends_on: str | None = None

STATES = ("pending", "sending", "sent", "failed", "unknown")
REPLIES = ("confirmed", "wrong_number", "opted_out", "other")


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{v}'" for v in values))


def upgrade() -> None:
    now = sa.func.now()
    op.create_table(
        "patient_confirmations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_no", sa.Integer, nullable=False),
        sa.Column("phone_e164", sa.String(16), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("template_version", sa.String(8), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="5"),
        sa.Column(
            "next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=now
        ),
        sa.Column("locked_by", sa.String(128)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("provider", sa.String(32)),
        sa.Column("provider_message_id", sa.String(64)),
        sa.Column("last_error", sa.String(128)),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.String(64)),
        sa.Column("reply", sa.String(16)),
        sa.Column("replied_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint(_in("state", STATES), name=op.f("ck_patient_confirmations_state")),
        sa.CheckConstraint(
            "reply IS NULL OR " + _in("reply", REPLIES),
            name=op.f("ck_patient_confirmations_reply"),
        ),
        sa.CheckConstraint(
            "(reply IS NULL) = (replied_at IS NULL)",
            name=op.f("ck_patient_confirmations_reply_complete"),
        ),
        sa.CheckConstraint(
            "state <> 'sent' OR sent_at IS NOT NULL",
            name=op.f("ck_patient_confirmations_sent_complete"),
        ),
        sa.CheckConstraint("segment_no >= 1", name=op.f("ck_patient_confirmations_segment_no")),
    )
    op.create_index(
        "ix_patient_confirmations_document_id", "patient_confirmations", ["document_id"]
    )
    op.create_index(
        "ix_patient_confirmations_phone", "patient_confirmations", ["phone_e164", "sent_at"]
    )
    op.create_index(
        "ix_patient_confirmations_due",
        "patient_confirmations",
        ["next_attempt_at"],
        postgresql_where=sa.text("state IN ('pending', 'sending')"),
    )


def downgrade() -> None:
    op.drop_index("ix_patient_confirmations_due", "patient_confirmations")
    op.drop_index("ix_patient_confirmations_phone", "patient_confirmations")
    op.drop_index("ix_patient_confirmations_document_id", "patient_confirmations")
    op.drop_table("patient_confirmations")
