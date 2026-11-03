"""Two channels in the ranking totals: explicit outcomes and implicit pseudo-outcomes
are kept apart so each can be centred on the user's own typical value for that
channel (recommender/pecking.py, Tastes). One shared centring read an enthusiast's
engaged-but-unclicked cards against their high explicit mean and buried them.

    user_stats.wi, ri, qi        the implicit channel's decayed count, sum, sum of squares
    user_tag_stats.di, ri        the same per (user, tag)

Existing rows start at zero in the new columns, which is wrong for pairs already
applied under the single channel; `python -m app.ranking --rebuild` (also part of
the nightly --offline pass) recomputes every row from the history and the signal
aggregates, so the totals are right after the next pass.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for col in ("wi", "ri", "qi"):
        op.add_column("user_stats", sa.Column(col, sa.Double(), server_default=sa.text("0"), nullable=False))
    for col in ("di", "ri"):
        op.add_column("user_tag_stats", sa.Column(col, sa.Double(), server_default=sa.text("0"), nullable=False))


def downgrade() -> None:
    for col in ("di", "ri"):
        op.drop_column("user_tag_stats", col)
    for col in ("wi", "ri", "qi"):
        op.drop_column("user_stats", col)
