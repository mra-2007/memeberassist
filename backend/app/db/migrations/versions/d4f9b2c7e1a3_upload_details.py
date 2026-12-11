"""Add uploads.conversation_id and uploads.details for explain-my-claim (Phase 9).

A statement is masked into the vault of the chat it was uploaded into, so the
upload records that conversation. ``details`` records how the text was read
(format, pages, text layer or OCR), the codes found and how many
instruction-like lines were removed — never document text.

Revision ID: d4f9b2c7e1a3
Revises: c3e8a1d2f4b6
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4f9b2c7e1a3"
down_revision = "c3e8a1d2f4b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("uploads", schema=None) as batch_op:
        batch_op.add_column(sa.Column("conversation_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )
        batch_op.create_foreign_key(
            "fk_uploads_conversation_id",
            "conversations",
            ["conversation_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_uploads_conversation_id", ["conversation_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("uploads", schema=None) as batch_op:
        batch_op.drop_index("ix_uploads_conversation_id")
        batch_op.drop_constraint("fk_uploads_conversation_id", type_="foreignkey")
        batch_op.drop_column("details")
        batch_op.drop_column("conversation_id")
