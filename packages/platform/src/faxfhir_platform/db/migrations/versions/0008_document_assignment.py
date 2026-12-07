"""Review queue (task 3.2): document assignment and a queue index.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

QUEUE_STATES = "state IN ('READY_FOR_REVIEW', 'NEEDS_ATTENTION')"


def upgrade() -> None:
    op.add_column("inbound_documents", sa.Column("assigned_to", sa.String(64)))
    op.add_column("inbound_documents", sa.Column("assigned_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        op.f("ck_inbound_documents_assignment_complete"),
        "inbound_documents",
        "(assigned_to IS NULL) = (assigned_at IS NULL)",
    )
    op.create_index(
        "ix_inbound_documents_queue",
        "inbound_documents",
        ["state", "sla_due_at"],
        postgresql_where=sa.text(QUEUE_STATES),
    )


def downgrade() -> None:
    op.drop_index("ix_inbound_documents_queue", table_name="inbound_documents")
    op.drop_constraint(
        op.f("ck_inbound_documents_assignment_complete"), "inbound_documents", type_="check"
    )
    op.drop_column("inbound_documents", "assigned_at")
    op.drop_column("inbound_documents", "assigned_to")
