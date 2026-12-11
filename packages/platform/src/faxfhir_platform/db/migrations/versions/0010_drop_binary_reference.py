"""Exactly-once writes (task 3.7, ADR 0015): the original fax is no longer a FHIR Binary.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_column("fhir_writes", "binary_reference")


def downgrade() -> None:
    op.add_column("fhir_writes", sa.Column("binary_reference", sa.String(128)))
