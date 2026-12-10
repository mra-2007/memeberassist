"""Widen messages.path to the gateway's outcome labels.

The gateway records how each reply was produced: answered from tools and
documents, not found, handed to a person, a safety route, blocked on input,
blocked on output, no language model available, or an internal error. The first
schema only allowed four labels, so the outcome was collapsed before storage
and the insights page could not tell an answer from a "not found".

Revision ID: b7d1e2f3a4c5
Revises: 9f2c54d436c1
Create Date: 2026-12-10
"""

from __future__ import annotations

from alembic import op

revision = "b7d1e2f3a4c5"
down_revision = "9f2c54d436c1"
branch_labels = None
depends_on = None

OLD = "path IS NULL OR path IN ('router_first', 'function_calling', 'safety_route', 'blocked')"
NEW = (
    "path IS NULL OR path IN ('router_first', 'function_calling', 'answered', 'not_found', "
    "'handoff', 'safety_route', 'blocked', 'blocked_output', 'llm_unavailable', 'error')"
)


def upgrade() -> None:
    with op.batch_alter_table("messages") as batch:
        batch.drop_constraint("ck_messages_path", type_="check")
        batch.create_check_constraint("ck_messages_path", NEW)


def downgrade() -> None:
    op.execute(
        "UPDATE messages SET path = 'function_calling' WHERE path IN "
        "('answered', 'not_found', 'handoff', 'blocked_output', 'llm_unavailable', 'error')"
    )
    with op.batch_alter_table("messages") as batch:
        batch.drop_constraint("ck_messages_path", type_="check")
        batch.create_check_constraint("ck_messages_path", OLD)
