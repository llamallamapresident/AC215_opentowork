"""Add the rsvps table: each user's private list.

One row per user and event, holding `going` (Must go) or `interested` (Might go).
The composite primary key is what makes POST /events/{id}/rsvp idempotent:
saving again changes the status of the existing row instead of adding one.
Deleting a user or an event takes their RSVPs with it.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-13
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rsvps",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "event_id"),
        sa.CheckConstraint("status IN ('going', 'interested')", name="rsvps_status_check"),
    )


def downgrade() -> None:
    op.drop_table("rsvps")
