"""Admin moderation on events: hidden, duplicate_of, admin_overrides, and the
events_effective view that applies the overrides.

The extractor upserts every scraped column on every run, so an admin edit
written into those columns would be gone the next morning. Edits therefore
live in columns the upsert never names:

    hidden            the event is kept but shown to nobody (cancelled, junk)
    duplicate_of      this row repeats another event; the feed shows that one
    admin_overrides   {"title": "...", "end_time": null, ...}: field values an
                      admin set by hand. A key that is present wins over the
                      scraped column, even when its value is null.
    admin_updated_at  when an admin last touched any of the above

`events_effective` is the events table with the overrides applied. Every read
that reaches a user (feed, My list, admin pages) selects from it, so the SQL
for "what is this event's title" exists once.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _override(column: str, cast: str = "") -> str:
    """SQL for one effective column: the override when the key exists, else the scraped value."""
    value = f"(e.admin_overrides->>'{column}'){cast}"
    return f"CASE WHEN e.admin_overrides ? '{column}' THEN {value} ELSE e.{column} END AS {column}"


EFFECTIVE_VIEW_SQL = f"""
CREATE VIEW events_effective AS
SELECT
    e.id,
    e.source_id,
    e.external_id,
    {_override("source_url")},
    {_override("title")},
    {_override("description")},
    {_override("category")},
    {_override("start_time", "::timestamptz")},
    {_override("end_time", "::timestamptz")},
    {_override("location_name")},
    {_override("location_address")},
    {_override("location_lat", "::double precision")},
    {_override("location_lng", "::double precision")},
    {_override("image_url")},
    {_override("rsvp_url")},
    e.tags,
    e.extracted_at,
    e.confidence,
    e.hidden,
    e.duplicate_of,
    e.admin_overrides,
    e.admin_updated_at
FROM events e
"""


def upgrade() -> None:
    op.add_column("events", sa.Column("hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column(
        "events",
        sa.Column("duplicate_of", sa.Integer(), sa.ForeignKey("events.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column("admin_overrides", sa.dialects.postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"),
                  nullable=False),
    )
    op.add_column("events", sa.Column("admin_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(EFFECTIVE_VIEW_SQL)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS events_effective")
    op.drop_column("events", "admin_updated_at")
    op.drop_column("events", "admin_overrides")
    op.drop_column("events", "duplicate_of")
    op.drop_column("events", "hidden")
