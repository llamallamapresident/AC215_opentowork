"""Index rsvps by event, for the "N going" count on every card.

The table's primary key is (user_id, event_id), which answers "is this user
going to this event" but not "how many people are going to this event": the
leading column is the user, so counting by event alone scans the table once per
event on the card. The same shape as the interactions lookup in the feed.

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-08
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # status is in the index so "count the ones going" is answered from it alone,
    # without reading the rows.
    op.create_index("rsvps_event_status_idx", "rsvps", ["event_id", "status"])


def downgrade() -> None:
    op.drop_index("rsvps_event_status_idx", table_name="rsvps")
