"""STUB: database layer for the backend.

What it stubs: a connection pool.
What it does: opens one psycopg connection per call using DATABASE_URL. The
schema now lives in alembic/versions/ and is applied by `alembic upgrade head`
before the server starts (see the Dockerfile), not by this module.
What the real version should do: pool connections, add an rsvps table, and
add a pgvector `embedding` column on events -- each as its own migration.
"""
import os

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://yardbird:yardbird@localhost:5432/yardbird")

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


def create_user(conn, email: str, password_hash: str) -> dict:
    """Insert one account. Raises psycopg.errors.UniqueViolation if the email is taken."""
    return conn.execute(
        "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id, email, created_at",
        (email, password_hash),
    ).fetchone()


def get_user_by_email(conn, email: str) -> dict | None:
    return conn.execute(
        "SELECT id, email, password_hash FROM users WHERE email = %s", (email,)
    ).fetchone()


def get_user_by_id(conn, user_id: int) -> dict | None:
    return conn.execute(
        "SELECT id, email FROM users WHERE id = %s", (user_id,)
    ).fetchone()


def event_exists(conn, event_id: int) -> bool:
    return conn.execute("SELECT 1 FROM events WHERE id = %s", (event_id,)).fetchone() is not None
