"""STUB: database layer for the backend.

What it stubs: a connection pool.
What it does: opens one psycopg connection per call using DATABASE_URL. The
schema now lives in alembic/versions/ and is applied by `alembic upgrade head`
before the server starts (see the Dockerfile), not by this module.
What the real version should do: pool connections, and add a pgvector
`embedding` column on events as its own migration.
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


# "Upcoming" means not over yet: an event in progress still counts. An event
# with no end time is treated as over once it starts.
UPCOMING = "COALESCE(e.end_time, e.start_time) >= now()"

# The keyset predicate. (start_time, id) is compared as a tuple, which is
# exactly the sort order, so it means "strictly after the last row of the
# previous page" with no ambiguity when several events start at the same time.
# Postgres can satisfy it from an index; OFFSET cannot, and OFFSET also skips
# or repeats rows when the underlying set shifts between pages.
AFTER_CURSOR = "AND (e.start_time, e.id) > (%(after_start)s::timestamptz, %(after_id)s)"

FEED_SQL = """
SELECT e.*, COALESCE(r.status, 'none') AS rsvp_status
FROM events e
LEFT JOIN rsvps r ON r.event_id = e.id AND r.user_id = %(user_id)s
WHERE {upcoming}
  AND NOT EXISTS (
      SELECT 1 FROM interactions i
      WHERE i.user_id = %(user_id)s AND i.event_id = e.id AND i.action = 'dislike'
  )
  {after}
ORDER BY e.start_time, e.id
LIMIT %(limit)s
"""

MY_RSVPS_SQL = f"""
SELECT e.*, r.status AS rsvp_status
FROM rsvps r
JOIN events e ON e.id = r.event_id
WHERE r.user_id = %(user_id)s AND {UPCOMING}
ORDER BY e.start_time, e.id
"""


def feed_rows(conn, user_id: int, limit: int, after: tuple | None = None) -> list[dict]:
    """One page of upcoming events this user has not disliked, soonest first,
    each with the user's `rsvp_status`. No ranking yet; the recommender will
    reorder this.

    `after` is the (start_time, id) of the last row the caller already has.
    Fetches one row beyond `limit` so the caller can tell whether another page
    exists without a second COUNT query.
    """
    params = {"user_id": user_id, "limit": limit + 1}
    clause = ""
    if after is not None:
        clause = AFTER_CURSOR
        params["after_start"], params["after_id"] = after
    sql = FEED_SQL.format(upcoming=UPCOMING, after=clause)
    return conn.execute(sql, params).fetchall()


def my_rsvp_rows(conn, user_id: int) -> list[dict]:
    """This user's saved events that are not over yet, both statuses, soonest first."""
    return conn.execute(MY_RSVPS_SQL, {"user_id": user_id}).fetchall()


def set_rsvp(conn, user_id: int, event_id: int, status: str) -> None:
    """Save an event to the user's list, or change the status if it is already there."""
    conn.execute(
        """
        INSERT INTO rsvps (user_id, event_id, status) VALUES (%s, %s, %s)
        ON CONFLICT (user_id, event_id) DO UPDATE SET status = EXCLUDED.status, updated_at = now()
        """,
        (user_id, event_id, status),
    )


def delete_rsvp(conn, user_id: int, event_id: int) -> None:
    """Remove an event from the user's list. Not an error if it was not there."""
    conn.execute("DELETE FROM rsvps WHERE user_id = %s AND event_id = %s", (user_id, event_id))
