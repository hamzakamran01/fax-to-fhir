"""Routing decision per document (F6): reasons, thresholds version, field assessments.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("inbound_documents", sa.Column("routing", postgresql.JSONB))


def downgrade() -> None:
    op.drop_column("inbound_documents", "routing")
