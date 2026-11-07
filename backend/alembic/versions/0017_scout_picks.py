"""Scout's picks, one set per user per day (app/scout.py).

    scout_picks  what the model picked for a user on a given day: the event ids and the
                 one-sentence reasons, how many were asked for and how many events it
                 read, a hash of the profile it read, the model and its token usage.
                 POST /me/picks answers from here for the rest of the day, so the model
                 is called once per user per day, or again when the profile changed or
                 more picks are asked for than were made.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0017"
down_revision: Union[str, None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scout_picks",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("for_day", sa.Date(), nullable=False),
        sa.Column("requested", sa.Integer(), nullable=False),
        sa.Column("candidates", sa.Integer(), nullable=False),
        sa.Column("picks", JSONB(), nullable=False),  # [{"event_id": int, "reason": str}], best first
        sa.Column("profile_hash", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("usage", JSONB(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "for_day"),
    )


def downgrade() -> None:
    op.drop_table("scout_picks")
