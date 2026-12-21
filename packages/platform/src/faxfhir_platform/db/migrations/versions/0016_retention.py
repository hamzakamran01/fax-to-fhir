"""Retention marks on documents (ADR 0031).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("inbound_documents", sa.Column("purged_at", sa.DateTime(timezone=True)))
    op.add_column("inbound_documents", sa.Column("original_purged_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("inbound_documents", "original_purged_at")
    op.drop_column("inbound_documents", "purged_at")
