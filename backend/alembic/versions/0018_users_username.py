"""Add users.username: the handle other people will see and search for.

Email stays the login and stays private; the username is the public name, so
the social features can show and find an account without exposing an address.

Existing rows are backfilled from the email's local part, cleaned to the
allowed characters and made unique with a numeric suffix, so the column can be
NOT NULL UNIQUE straight away rather than nullable forever. The backfill is
deterministic: the same database produces the same names on every run.

Uniqueness is on the stored value and the app lowercases before writing, so
`Simon` and `simon` are one account -- the same rule as email.

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# local part -> allowed characters only; too short gets padded; duplicates get a
# suffix. left(cand, 16) on the suffixed branch keeps the result inside 20.
BACKFILL = """
WITH cleaned AS (
    SELECT id, regexp_replace(lower(split_part(email, '@', 1)), '[^a-z0-9_]', '', 'g') AS raw
    FROM users
), candidate AS (
    SELECT id, left(CASE WHEN length(raw) >= 3 THEN raw ELSE raw || 'user' END, 20) AS cand
    FROM cleaned
), numbered AS (
    SELECT id, cand, row_number() OVER (PARTITION BY cand ORDER BY id) AS rn
    FROM candidate
)
UPDATE users u
SET username = CASE WHEN n.rn = 1 THEN n.cand ELSE left(n.cand, 16) || n.rn::text END
FROM numbered n
WHERE u.id = n.id
"""


def upgrade() -> None:
    op.add_column("users", sa.Column("username", sa.Text(), nullable=True))
    op.execute(BACKFILL)
    op.alter_column("users", "username", nullable=False)
    op.create_unique_constraint("users_username_key", "users", ["username"])
    # The shape the app enforces too, so a bad name cannot be written by any path.
    op.create_check_constraint("users_username_check", "users", "username ~ '^[a-z0-9_]{3,20}$'")


def downgrade() -> None:
    op.drop_constraint("users_username_check", "users", type_="check")
    op.drop_constraint("users_username_key", "users", type_="unique")
    op.drop_column("users", "username")
