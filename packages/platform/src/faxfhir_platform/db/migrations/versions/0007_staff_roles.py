"""Staff roles (RBAC, task 3.1): one role per Medplum Practitioner.

Identity is Medplum's; the role is ours, so role changes are audited in the
hash chain like every other decision.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

ROLES = ("coordinator", "supervisor", "admin")


def upgrade() -> None:
    op.create_table(
        "staff_roles",
        sa.Column("practitioner_id", sa.String(64), primary_key=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("granted_by", sa.String(128), nullable=False),
        sa.Column(
            "granted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "role IN ({})".format(", ".join(f"'{r}'" for r in ROLES)), name="staff_role"
        ),
    )


def downgrade() -> None:
    op.drop_table("staff_roles")
