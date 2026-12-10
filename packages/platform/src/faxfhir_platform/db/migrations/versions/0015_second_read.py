"""Independent second read of identifiers (ADR 0024).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("extractions", sa.Column("second_read", postgresql.JSONB))


def downgrade() -> None:
    op.drop_column("extractions", "second_read")
