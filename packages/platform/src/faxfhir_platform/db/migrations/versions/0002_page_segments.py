"""Page segment number for packet splitting (F3).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("segment_no", sa.Integer))
    op.create_check_constraint(
        "segment_no_positive", "pages", "segment_no IS NULL OR segment_no >= 1"
    )


def downgrade() -> None:
    op.drop_constraint("segment_no_positive", "pages", type_="check")
    op.drop_column("pages", "segment_no")
