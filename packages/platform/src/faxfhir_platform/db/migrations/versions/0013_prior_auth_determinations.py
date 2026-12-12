"""Prior auth determinations (task 5.2): what a payer determination fax says.

One row per ``prior_auth_decision`` segment, written by the classify stage from
OCR words (no model call). ``result`` is the parsed determination with evidence
(PHI: member name and id), never logged. ``outcome`` repeats the outcome code for
queries and counts. The link to a referral segment is set by staff only, and
both ends must exist: a link is an app-side note, not a FHIR write.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | None = None
depends_on: str | None = None

OUTCOMES = ("approved", "partially_approved", "denied", "pended")


def upgrade() -> None:
    now = sa.func.now()
    outcomes = ", ".join(f"'{o}'" for o in OUTCOMES)
    op.create_table(
        "prior_auth_determinations",
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("segment_no", sa.Integer, primary_key=True),
        sa.Column("parser_version", sa.String(8), nullable=False),
        sa.Column("result", postgresql.JSONB, nullable=False),
        sa.Column("outcome", sa.String(24)),
        sa.Column(
            "linked_document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("inbound_documents.id", ondelete="SET NULL"),
        ),
        sa.Column("linked_segment_no", sa.Integer),
        sa.Column("linked_by", sa.String(64)),
        sa.Column("linked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint(
            f"outcome IS NULL OR outcome IN ({outcomes})",
            name=op.f("ck_prior_auth_determinations_outcome"),
        ),
        sa.CheckConstraint("segment_no >= 1", name=op.f("ck_prior_auth_determinations_segment_no")),
        sa.CheckConstraint(
            "(linked_document_id IS NULL) = (linked_segment_no IS NULL)"
            " AND (linked_document_id IS NULL) = (linked_by IS NULL)"
            " AND (linked_document_id IS NULL) = (linked_at IS NULL)",
            name=op.f("ck_prior_auth_determinations_link_complete"),
        ),
        sa.CheckConstraint(
            "linked_document_id IS NULL OR linked_document_id <> document_id",
            name=op.f("ck_prior_auth_determinations_not_self"),
        ),
    )
    op.create_index(
        "ix_prior_auth_determinations_linked",
        "prior_auth_determinations",
        ["linked_document_id", "linked_segment_no"],
        postgresql_where=sa.text("linked_document_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_prior_auth_determinations_linked", "prior_auth_determinations")
    op.drop_table("prior_auth_determinations")
