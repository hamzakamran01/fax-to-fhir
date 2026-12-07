"""Patient match per extraction segment (F7).

One row per segment: the decision, the best candidate and every scored candidate
(FHIR ids and per-feature similarities only, no demographics).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

DECISIONS = ("existing", "possible_duplicate", "new", "insufficient_data")


def upgrade() -> None:
    op.create_table(
        "patient_matches",
        sa.Column("document_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("segment_no", sa.Integer, primary_key=True),
        sa.Column("matcher_version", sa.String(16), nullable=False),
        sa.Column("fhir_server", sa.String(32), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("best_fhir_id", sa.String(64)),
        sa.Column("best_score", sa.Float),
        sa.Column("candidates", postgresql.JSONB, nullable=False),
        sa.Column("candidate_count", sa.Integer, nullable=False),
        sa.Column("query_count", sa.Integer, nullable=False),
        sa.Column("search_truncated", sa.Boolean, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "segment_no"],
            ["extractions.document_id", "extractions.segment_no"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "decision IN ({})".format(", ".join(f"'{d}'" for d in DECISIONS)),
            name="patient_match_decision",
        ),
        sa.CheckConstraint(
            "decision <> 'existing' OR best_fhir_id IS NOT NULL",
            name="patient_match_existing_has_id",
        ),
    )


def downgrade() -> None:
    op.drop_table("patient_matches")
