"""Why a card is here: the two tables behind the feed's new score parts and its
reasons (docs/decisions/0007-reasons-and-streams.md).

    tag_similarity   which tags ride the same events, from the nightly pass
                     (recommender/pecking.cooccurrence): the discount that keeps a
                     synonym pair, or a category and its own keywords, from scoring
                     twice. Stored both ways round so one lookup finds a pair.
    user_neighbours  who shares each user's tastes (pecking.neighbours): the top
                     ten per user from the nightly pass. The feed sums the
                     similarities of the neighbours who saved an event into its
                     "people with tastes like yours" part.

Both are rewritten whole by `python -m app.ranking --offline`. Empty tables mean no
discount and no neighbours, which is what a fresh database has until its first pass.

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-05
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tag_similarity",
        sa.Column("tag_a", sa.Text(), nullable=False),
        sa.Column("tag_b", sa.Text(), nullable=False),
        sa.Column("m", sa.Double(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tag_a", "tag_b"),
    )
    op.create_table(
        "user_neighbours",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("neighbour_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("similarity", sa.Double(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "neighbour_id"),
    )


def downgrade() -> None:
    op.drop_table("user_neighbours")
    op.drop_table("tag_similarity")
