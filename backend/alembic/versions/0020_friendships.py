"""Mutual friendships: one row per pair, requested by one side and accepted by the other.

The pair is stored canonically -- user_lo is always the smaller id -- with a
CHECK enforcing it. That is what makes "A and B are connected" one row rather
than two, so A asking B and B asking A cannot both exist, and "are we friends"
is a single lookup instead of an OR over two columns.

    status        'pending' until the other side accepts, then 'accepted'
    requested_by  which of the two asked; the other one is the only one who
                  can accept. CHECKed to be one of the pair, so a third party
                  cannot be recorded as the asker.

Declining, cancelling and unfriending are all the same act on this table: the
row goes away. Nothing records a refusal, so a declined request can be sent
again -- blocking is a separate feature and deliberately not this one.

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "friendships",
        sa.Column("user_lo", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_hi", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("user_lo", "user_hi"),
        sa.CheckConstraint("user_lo < user_hi", name="friendships_order_check"),
        sa.CheckConstraint("status IN ('pending', 'accepted')", name="friendships_status_check"),
        sa.CheckConstraint("requested_by IN (user_lo, user_hi)", name="friendships_requester_check"),
    )
    # The primary key covers lookups that start from user_lo; this one covers the
    # other side, which every "my friends" query needs for half its rows.
    op.create_index("friendships_hi_idx", "friendships", ["user_hi", "status"])


def downgrade() -> None:
    op.drop_index("friendships_hi_idx", table_name="friendships")
    op.drop_table("friendships")
