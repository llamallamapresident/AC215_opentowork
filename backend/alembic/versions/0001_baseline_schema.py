"""Baseline schema: events, users, interactions.

This reproduces exactly the SQL that app/db.py used to run on every startup,
including `IF NOT EXISTS` on each table and the seeded demo user. Keeping it
idempotent means a database created by the old startup path upgrades cleanly
instead of failing on "relation already exists" -- nobody has to wipe their
pgdata volume to move onto migrations.

Later migrations are written as ordinary op.* calls; only this baseline needs
to tolerate a database that already matches it.

Revision ID: 0001
Revises:
Create Date: 2026-10-12
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


BASELINE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id               SERIAL PRIMARY KEY,
    source_id        TEXT NOT NULL,
    external_id      TEXT NOT NULL,
    source_url       TEXT NOT NULL,
    title            TEXT NOT NULL,
    description      TEXT,
    category         TEXT,
    start_time       TIMESTAMPTZ NOT NULL,
    end_time         TIMESTAMPTZ,
    location_name    TEXT,
    location_address TEXT,
    location_lat     DOUBLE PRECISION,
    location_lng     DOUBLE PRECISION,
    image_url        TEXT,
    rsvp_url         TEXT,
    tags             TEXT[] NOT NULL DEFAULT '{}',
    extracted_at     TIMESTAMPTZ NOT NULL,
    confidence       DOUBLE PRECISION,
    UNIQUE (source_id, external_id)
);

CREATE TABLE IF NOT EXISTS users (
    id    SERIAL PRIMARY KEY,
    email TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS interactions (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    event_id   INTEGER NOT NULL REFERENCES events(id),
    action     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The one hardcoded user every request acts as until auth exists.
INSERT INTO users (id, email) VALUES (1, 'demo@example.com') ON CONFLICT (id) DO NOTHING;
-- Inserting an explicit id does not advance the sequence; move it past 1.
SELECT setval('users_id_seq', GREATEST((SELECT MAX(id) FROM users), 1));
"""


def upgrade() -> None:
    op.execute(BASELINE_SQL)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interactions")
    op.execute("DROP TABLE IF EXISTS events")
    op.execute("DROP TABLE IF EXISTS users")
