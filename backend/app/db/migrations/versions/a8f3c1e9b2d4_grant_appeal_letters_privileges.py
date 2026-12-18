"""Grant the app's connecting role explicit DML privileges on appeal_letters.

``CREATE TABLE`` only gives full privileges to the role that ran the
migration. Where that role is not the one the running app connects as (for
example a migration run by an owner/admin role while the app uses a
narrower one), every table added after the roles diverged needs its own
explicit grant. ``appeal_letters`` (added in ``c3e8a1d2f4b6``) never got
one, which is why ``INSERT`` failed there: not a code bug in
``appeals.save()``, but the table-level grant. Granting to whichever role
runs this migration is a no-op where migrations and the app share one role
(the local docker-compose setup) and the fix where they do not.

Revision ID: a8f3c1e9b2d4
Revises: d4f9b2c7e1a3
Create Date: 2026-12-17
"""

from __future__ import annotations

from alembic import op

revision = "a8f3c1e9b2d4"
down_revision = "d4f9b2c7e1a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return  # SQLite (dev fallback, tests) has no GRANT model.
    role = bind.engine.url.username
    if not role:
        return
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON appeal_letters TO "{role}"')
    op.execute(f'GRANT USAGE, SELECT ON SEQUENCE appeal_letters_id_seq TO "{role}"')


def downgrade() -> None:
    pass  # Revoking a role's access to its own table is not a safe downgrade.
