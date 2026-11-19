"""Index interactions by (user, event, newest first), for "the latest interaction" lookups.

Every card the feed builds asks what the user last did about the event twice (db.LIKED,
and the dislike filter that hides Not for me), the ranking's history and outcome
queries ask the same through a lateral join, and the only index on the table was its
primary key, so each of those was a scan of the whole table, once per row. This index
answers each with one descent: (user_id, event_id) finds the pair, and the trailing
(created_at DESC, id DESC) is exactly the ORDER BY of those lookups, so the first entry
is the answer. The same shape as 0019's index on rsvps.

Raw SQL with IF [NOT] EXISTS both ways, so applying it to a database that already has
the index (or rolling back one that never had it) is harmless.

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-18
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS interactions_user_event_latest_idx"
               " ON interactions (user_id, event_id, created_at DESC, id DESC)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS interactions_user_event_latest_idx")
