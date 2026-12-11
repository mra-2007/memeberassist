"""Add appeal_letters: drafted internal-appeal letters, stored masked.

Revision ID: c3e8a1d2f4b6
Revises: b7d1e2f3a4c5
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c3e8a1d2f4b6"
down_revision = "b7d1e2f3a4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "appeal_letters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "claim_id",
            sa.String(length=24),
            sa.ForeignKey("claims.claim_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("denial_code", sa.String(length=32), nullable=True),
        sa.Column("body_masked", sa.Text(), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("model_used", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_appeal_letters_user_id", "appeal_letters", ["user_id"])
    op.create_index("ix_appeal_letters_claim_id", "appeal_letters", ["claim_id"])
    op.create_index("ix_appeal_letters_conversation_id", "appeal_letters", ["conversation_id"])
    op.create_index("ix_appeal_letters_created_at", "appeal_letters", ["created_at"])


def downgrade() -> None:
    op.drop_table("appeal_letters")
