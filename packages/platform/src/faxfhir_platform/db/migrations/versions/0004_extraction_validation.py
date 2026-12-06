"""Validator results per extraction (F5).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("extractions", sa.Column("validation", postgresql.JSONB))


def downgrade() -> None:
    op.drop_column("extractions", "validation")
