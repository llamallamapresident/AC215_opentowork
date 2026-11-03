"""When each (user, tag) last saw evidence. Exploration (recommender/pecking.py,
Tastes.familiarity) treats a category the user has not reacted to lately as
unknown again, so a taste that changed gets a second look; the taste itself
keeps its longer memory. Existing rows start NULL, which reads as never met;
the next `python -m app.ranking --rebuild` (part of the nightly pass) fills it
from the history.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("user_tag_stats", sa.Column("last_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("user_tag_stats", "last_at")
