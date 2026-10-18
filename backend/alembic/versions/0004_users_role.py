"""Add users.role: 'user' or 'admin'.

Every existing account becomes a plain user. Nothing in the schema makes
anyone an admin: the backend promotes the addresses listed in ADMIN_EMAILS
when they log in, and an admin can promote others through the API. Keeping
the promotion out of the migration means a fresh database has no admin until
someone is deliberately named one.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.Text(), server_default="user", nullable=False))
    op.create_check_constraint("users_role_check", "users", "role IN ('user', 'admin')")


def downgrade() -> None:
    op.drop_constraint("users_role_check", "users", type_="check")
    op.drop_column("users", "role")
