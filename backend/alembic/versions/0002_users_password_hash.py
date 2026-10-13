"""Add users.password_hash.

Nullable on purpose. The baseline seeds a demo user (id 1) that rows in
`interactions` already reference, so the column cannot be NOT NULL without
inventing a password for it. A NULL hash means "this account cannot log in",
which is exactly right for the demo user: app/security.py treats NULL as a
failed verification, so it can never be authenticated into.

Every account created through /auth/register always has a hash.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-13
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "created_at")
    op.drop_column("users", "password_hash")
