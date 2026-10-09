"""STUB: database layer for the backend.

What it stubs: a real persistence layer with migrations and a connection pool.
What it does: opens one psycopg connection per call using DATABASE_URL, creates
the three MVP tables with plain SQL on startup, and seeds user 1.
What the real version should do: use a migration tool (for example Alembic)
instead of CREATE TABLE IF NOT EXISTS, pool connections, add password_hash to
users, add an rsvps table, and add a pgvector `embedding` column on events.
"""
import os

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://yardbird:yardbird@localhost:5432/yardbird")

# Columns mirror contracts/event.schema.json; `location` is flattened into four columns.
SCHEMA_SQL = """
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

UPSERT_EVENT_SQL = """
INSERT INTO events (
    source_id, external_id, source_url, title, description, category,
    start_time, end_time, location_name, location_address, location_lat, location_lng,
    image_url, rsvp_url, tags, extracted_at, confidence
) VALUES (
    %(source_id)s, %(external_id)s, %(source_url)s, %(title)s, %(description)s, %(category)s,
    %(start_time)s::timestamptz, %(end_time)s::timestamptz,
    %(location_name)s, %(location_address)s, %(location_lat)s, %(location_lng)s,
    %(image_url)s, %(rsvp_url)s, %(tags)s, %(extracted_at)s::timestamptz, %(confidence)s
)
ON CONFLICT (source_id, external_id) DO UPDATE SET
    source_url = EXCLUDED.source_url,
    title = EXCLUDED.title,
    description = EXCLUDED.description,
    category = EXCLUDED.category,
    start_time = EXCLUDED.start_time,
    end_time = EXCLUDED.end_time,
    location_name = EXCLUDED.location_name,
    location_address = EXCLUDED.location_address,
    location_lat = EXCLUDED.location_lat,
    location_lng = EXCLUDED.location_lng,
    image_url = EXCLUDED.image_url,
    rsvp_url = EXCLUDED.rsvp_url,
    tags = EXCLUDED.tags,
    extracted_at = EXCLUDED.extracted_at,
    confidence = EXCLUDED.confidence
RETURNING (xmax = 0) AS inserted
"""


def connect():
    """One fresh connection per request. `with connect() as conn:` commits on exit."""
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def create_tables_and_seed():
    with connect() as conn:
        conn.execute(SCHEMA_SQL)


def upsert_event(conn, event: dict) -> bool:
    """Insert or overwrite one event. Returns True if it was new, False if updated."""
    location = event.get("location") or {}
    row = conn.execute(
        UPSERT_EVENT_SQL,
        {
            "source_id": event["source_id"],
            "external_id": event["external_id"],
            "source_url": event["source_url"],
            "title": event["title"],
            "description": event.get("description"),
            "category": event.get("category"),
            "start_time": event["start_time"],
            "end_time": event.get("end_time"),
            "location_name": location.get("name"),
            "location_address": location.get("address"),
            "location_lat": location.get("lat"),
            "location_lng": location.get("lng"),
            "image_url": event.get("image_url"),
            "rsvp_url": event.get("rsvp_url"),
            "tags": event.get("tags") or [],
            "extracted_at": event["extracted_at"],
            "confidence": event.get("confidence"),
        },
    ).fetchone()
    # xmax = 0 is the Postgres idiom for "this row was inserted, not updated, by this statement".
    return bool(row["inserted"])
