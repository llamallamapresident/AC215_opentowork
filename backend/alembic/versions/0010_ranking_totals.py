"""Pecking Order's running totals: what the feed ranking reads.

    user_stats      per user: w, r, q (the decayed count, sum and sum of squares
                    of their raw signals) and as_of, the instant every total of
                    theirs is decayed to
    user_tag_stats  per (user, keyword): d and r, the same sums over the user's
                    outcomes whose event carries that keyword; the rows share
                    the user's as_of

recommender/DESIGN.md 2.2 is the math, recommender/pecking.py moves these, and
backend/app/ranking.py stores them. They are a cache of the history (rsvps and
interactions), never a source of truth: every interaction and RSVP write moves
the totals in the same transaction, `python -m app.ranking --rebuild` recomputes
them from scratch, and `--check` shows that the two agree.

tag_slug is plain text, not a foreign key: the vocabulary is the open keyword
set (event_keywords), whose slugs get merged and retired, and a row for a slug
that no longer exists costs nothing but a rebuild. Taxonomy tags are a separate,
user-facing set and are not in here by decision (2026-10-29).

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-29
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_stats",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("w", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column("r", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column("q", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "user_tag_stats",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tag_slug", sa.Text(), nullable=False),
        sa.Column("d", sa.Double(), nullable=False),
        sa.Column("r", sa.Double(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "tag_slug"),
    )


def downgrade() -> None:
    op.drop_table("user_tag_stats")
    op.drop_table("user_stats")
