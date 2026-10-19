"""STUB: database layer for the backend.

What it stubs: a connection pool.
What it does: opens one psycopg connection per call using DATABASE_URL. The
schema lives in alembic/versions/ and is applied by `alembic upgrade head`
before the server starts (see the Dockerfile), not by this module.

Reads that reach a user go through the `events_effective` view (migration
0005), which applies an admin's field overrides on top of the scraped values.
The extractor's upsert only ever touches the scraped columns, so an edit made
in the admin UI survives the next scraping run.

What the real version should do: pool connections, and add a pgvector
`embedding` column on events as its own migration.
"""
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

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
RETURNING id, (xmax = 0) AS inserted
"""


def connect():
    """One fresh connection per request. `with connect() as conn:` commits on exit."""
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _upsert(conn, event: dict) -> dict:
    location = event.get("location") or {}
    return conn.execute(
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


def upsert_event(conn, event: dict) -> bool:
    """Insert or overwrite one event's scraped columns. Returns True if it was new, False if updated.

    Never touches hidden, duplicate_of, or admin_overrides: those are the admin's.
    """
    # xmax = 0 is the Postgres idiom for "this row was inserted, not updated, by this statement".
    return bool(_upsert(conn, event)["inserted"])


def insert_event_returning_id(conn, event: dict) -> int:
    """Same upsert, but hands back the row id. Used for events an admin adds by hand."""
    return int(_upsert(conn, event)["id"])


# -- users ------------------------------------------------------------------

def create_user(conn, email: str, password_hash: str, role: str = "user") -> dict:
    """Insert one account. Raises psycopg.errors.UniqueViolation if the email is taken."""
    return conn.execute(
        "INSERT INTO users (email, password_hash, role) VALUES (%s, %s, %s) RETURNING id, email, role, created_at",
        (email, password_hash, role),
    ).fetchone()


def get_user_by_email(conn, email: str) -> dict | None:
    return conn.execute(
        "SELECT id, email, role, password_hash FROM users WHERE email = %s", (email,)
    ).fetchone()


def get_user_by_id(conn, user_id: int) -> dict | None:
    return conn.execute(
        "SELECT id, email, role FROM users WHERE id = %s", (user_id,)
    ).fetchone()


def list_users(conn) -> list[dict]:
    return conn.execute("SELECT id, email, role, created_at FROM users ORDER BY id").fetchall()


def set_user_role(conn, user_id: int, role: str) -> dict | None:
    """Change one account's role. Returns the account, or None if there is no such id."""
    return conn.execute(
        "UPDATE users SET role = %s WHERE id = %s RETURNING id, email, role, created_at",
        (role, user_id),
    ).fetchone()


# -- events as users see them ------------------------------------------------

def event_exists(conn, event_id: int) -> bool:
    return conn.execute("SELECT 1 FROM events WHERE id = %s", (event_id,)).fetchone() is not None


# "Upcoming" means not over yet: an event in progress still counts. An event
# with no end time is treated as over once it starts.
UPCOMING = "COALESCE(e.end_time, e.start_time) >= now()"
# What the feed may show: not hidden by an admin, and not a copy of another event.
VISIBLE = "NOT e.hidden AND e.duplicate_of IS NULL"

# "I'm interested": the user's latest signal about the event is a like. Every Must go
# and Might go also sends one; a skip after it withdraws the interest without hiding
# the event the way a dislike does.
LIKED = """
COALESCE((
    SELECT i.action = 'like' FROM interactions i
    WHERE i.user_id = %(user_id)s AND i.event_id = e.id
    ORDER BY i.created_at DESC, i.id DESC
    LIMIT 1
), false) AS liked
"""

FEED_SQL = f"""
SELECT e.*, COALESCE(r.status, 'none') AS rsvp_status, {LIKED}
FROM events_effective e
LEFT JOIN rsvps r ON r.event_id = e.id AND r.user_id = %(user_id)s
WHERE {UPCOMING} AND {VISIBLE}
  -- Hidden while the user's latest signal about it is a dislike, so undoing Not for
  -- me (a like or skip after it) brings it back.
  AND COALESCE((
      SELECT i.action FROM interactions i
      WHERE i.user_id = %(user_id)s AND i.event_id = e.id
      ORDER BY i.created_at DESC, i.id DESC
      LIMIT 1
  ), '') <> 'dislike'
ORDER BY e.start_time, e.id
"""

# A saved event stays on the list even if an admin later marks it a duplicate
# (the user chose that row); a hidden one does not.
MY_RSVPS_SQL = f"""
SELECT e.*, r.status AS rsvp_status, {LIKED}
FROM rsvps r
JOIN events_effective e ON e.id = r.event_id
WHERE r.user_id = %(user_id)s AND {UPCOMING} AND NOT e.hidden
ORDER BY e.start_time, e.id
"""


def feed_rows(conn, user_id: int) -> list[dict]:
    """Upcoming, visible events this user has not (last) disliked, soonest first, each
    with the user's `rsvp_status` and `liked`. No ranking yet; the recommender will reorder this."""
    return conn.execute(FEED_SQL, {"user_id": user_id}).fetchall()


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


# -- events as admins see them -----------------------------------------------

# The columns an admin may override. Same list as the events_effective view.
OVERRIDABLE_FIELDS = (
    "title", "description", "category", "start_time", "end_time",
    "location_name", "location_address", "location_lat", "location_lng",
    "image_url", "rsvp_url", "source_url",
)

# Effective values, the scraped value behind each overridable field (so the UI
# can show what an edit replaced), and how users have reacted to the event.
ADMIN_EVENT_SELECT = f"""
SELECT e.*,
       {", ".join(f"raw.{f} AS scraped_{f}" for f in OVERRIDABLE_FIELDS)},
       (SELECT count(*) FROM interactions i WHERE i.event_id = e.id AND i.action = 'like') AS likes,
       (SELECT count(*) FROM interactions i WHERE i.event_id = e.id AND i.action = 'dislike') AS dislikes,
       (SELECT count(*) FROM rsvps r WHERE r.event_id = e.id) AS rsvps,
       count(*) OVER () AS total
FROM events_effective e
JOIN events raw ON raw.id = e.id
"""

ADMIN_EVENTS_SQL = ADMIN_EVENT_SELECT + """
WHERE (%(q)s::text IS NULL
       OR e.title ILIKE '%%' || %(q)s::text || '%%'
       OR e.description ILIKE '%%' || %(q)s::text || '%%')
  AND (%(source_id)s::text IS NULL OR e.source_id = %(source_id)s::text)
  AND (%(hidden)s::boolean IS NULL OR e.hidden = %(hidden)s::boolean)
  AND (%(max_confidence)s::float8 IS NULL OR e.confidence <= %(max_confidence)s::float8)
  AND (%(include_past)s::boolean OR COALESCE(e.end_time, e.start_time) >= now())
ORDER BY e.start_time, e.id
LIMIT %(limit)s OFFSET %(offset)s
"""


def admin_event(conn, event_id: int) -> dict | None:
    return conn.execute(ADMIN_EVENT_SELECT + " WHERE e.id = %s", (event_id,)).fetchone()


def admin_events(conn, *, q: str | None = None, source_id: str | None = None, hidden: bool | None = None,
                 max_confidence: float | None = None, include_past: bool = False,
                 limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
    """One page of events for the admin list, plus the total that matched the filters."""
    rows = conn.execute(ADMIN_EVENTS_SQL, {
        "q": q or None, "source_id": source_id or None, "hidden": hidden,
        "max_confidence": max_confidence, "include_past": include_past,
        "limit": limit, "offset": offset,
    }).fetchall()
    return rows, (int(rows[0]["total"]) if rows else 0)


def set_event_overrides(conn, event_id: int, overrides: dict) -> None:
    """Replace the admin's field edits for one event. {} means none."""
    conn.execute(
        "UPDATE events SET admin_overrides = %s, admin_updated_at = now() WHERE id = %s",
        (Jsonb(overrides), event_id),
    )


def set_event_hidden(conn, event_id: int, hidden: bool) -> None:
    conn.execute("UPDATE events SET hidden = %s, admin_updated_at = now() WHERE id = %s", (hidden, event_id))


def set_event_duplicate_of(conn, event_id: int, duplicate_of: int | None) -> None:
    conn.execute(
        "UPDATE events SET duplicate_of = %s, admin_updated_at = now() WHERE id = %s",
        (duplicate_of, event_id),
    )


SOURCE_STATS_SQL = """
SELECT e.source_id,
       count(*)                                                        AS events,
       count(*) FILTER (WHERE COALESCE(e.end_time, e.start_time) >= now()) AS upcoming,
       count(*) FILTER (WHERE e.hidden)                                AS hidden,
       count(*) FILTER (WHERE e.duplicate_of IS NOT NULL)              AS duplicates,
       count(*) FILTER (WHERE e.admin_overrides <> '{}'::jsonb)        AS edited,
       max(e.extracted_at)                                             AS last_extracted_at,
       avg(e.confidence)                                               AS avg_confidence
FROM events_effective e
GROUP BY e.source_id
ORDER BY e.source_id
"""


def source_stats(conn) -> list[dict]:
    """One row per source_id: how many events it has and when it last delivered."""
    return conn.execute(SOURCE_STATS_SQL).fetchall()
