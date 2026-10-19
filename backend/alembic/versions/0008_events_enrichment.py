"""Bookkeeping for the classifier on events.

    enriched_at     when the model last classified this event
    enriched_hash   a hash of what the model was shown (title, description,
                    location, source hints, prompt and taxonomy versions).
                    The next run skips the event while it matches, so an
                    unchanged event costs nothing
    enriched_model  which model answered, for the eval and for re-runs after
                    a model change

Columns the extractor's upsert never names, like the admin ones, so a
re-scrape of an unchanged event keeps its classification.

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("events", sa.Column("enriched_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("events", sa.Column("enriched_hash", sa.Text(), nullable=True))
    op.add_column("events", sa.Column("enriched_model", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "enriched_model")
    op.drop_column("events", "enriched_hash")
    op.drop_column("events", "enriched_at")
