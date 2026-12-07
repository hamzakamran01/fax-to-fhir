"""Tracing and cost (task 3.8): one row per stage attempt with duration and usage.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None

OUTCOMES = "outcome IN ('succeeded', 'retry_scheduled', 'dead', 'lease_lost')"


def upgrade() -> None:
    money = sa.Numeric(12, 6)
    op.create_table(
        "stage_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "document_id",
            UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", UUID(as_uuid=True), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("stage_version", sa.String(16), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_class", sa.String(64)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        sa.Column("model_calls", sa.Integer, nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("model_cost_usd", money, nullable=False, server_default="0"),
        sa.Column("ocr_pages", sa.Integer, nullable=False, server_default="0"),
        sa.Column("ocr_cost_usd", money, nullable=False, server_default="0"),
        sa.CheckConstraint(OUTCOMES, name=op.f("ck_stage_runs_outcome")),
        sa.CheckConstraint("duration_ms >= 0", name=op.f("ck_stage_runs_duration")),
    )
    op.create_index("ix_stage_runs_document_id", "stage_runs", ["document_id"])
    op.create_index("ix_stage_runs_stage_started_at", "stage_runs", ["stage", "started_at"])


def downgrade() -> None:
    op.drop_table("stage_runs")
