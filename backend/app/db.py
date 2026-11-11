"""STUB: database layer for the backend.

What it stubs: a connection pool.
What it does: opens one psycopg connection per call using DATABASE_URL. The
schema lives in alembic/versions/ and is applied by `alembic upgrade head`
before the server starts (see the Dockerfile), not by this module.

Reads that reach a user go through the `events_effective` view (migration
0005), which applies an admin's field overrides on top of the scraped values.
The extractor's upsert only ever touches the scraped columns, so an edit made
in the admin UI survives the next scraping run.

The RAG index (event_chunks, pgvector) is written and read by app/rag.py;
migration 0009 creates it.

What the real version should do: pool connections.
"""
import os
from datetime import datetime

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


def upsert_event_with_id(conn, event: dict) -> tuple[int, bool]:
    """Same upsert, returning (id, inserted). Ingest needs the id to apply the rule tags."""
    row = _upsert(conn, event)
    return int(row["id"]), bool(row["inserted"])


# -- users ------------------------------------------------------------------

# What a User (contracts/openapi.yaml) is made of. `onboarded` is whether the account
# has saved a profile yet (migration 0016), which decides whether the frontend shows
# the onboarding questionnaire.
USER_COLUMNS = "id, email, username, role, created_at, (onboarded_at IS NOT NULL) AS onboarded"


def create_user(conn, email: str, username: str, password_hash: str, role: str = "user") -> dict:
    """Insert one account.

    Raises psycopg.errors.UniqueViolation if the email or the username is taken;
    the caller reads `exc.diag.constraint_name` to tell which.
    """
    return conn.execute(
        f"INSERT INTO users (email, username, password_hash, role) VALUES (%s, %s, %s, %s) RETURNING {USER_COLUMNS}",
        (email, username, password_hash, role),
    ).fetchone()


def set_username(conn, user_id: int, username: str) -> dict | None:
    """Change one account's handle. Raises psycopg.errors.UniqueViolation when it
    is taken by someone else; setting it to its current value is a no-op update,
    not a conflict, because it is the same row."""
    return conn.execute(
        f"UPDATE users SET username = %s WHERE id = %s RETURNING {USER_COLUMNS}",
        (username, user_id),
    ).fetchone()


def get_user_by_username(conn, username: str) -> dict | None:
    """The account with this username, or None. Usernames are stored lowercased."""
    return conn.execute(
        f"SELECT {USER_COLUMNS} FROM users WHERE username = %s", (username,)
    ).fetchone()


def get_user_by_email(conn, email: str) -> dict | None:
    return conn.execute(
        f"SELECT {USER_COLUMNS}, password_hash FROM users WHERE email = %s", (email,)
    ).fetchone()


def get_user_by_id(conn, user_id: int) -> dict | None:
    return conn.execute(
        f"SELECT {USER_COLUMNS} FROM users WHERE id = %s", (user_id,)
    ).fetchone()


def list_users(conn) -> list[dict]:
    return conn.execute(f"SELECT {USER_COLUMNS} FROM users ORDER BY id").fetchall()


def set_user_role(conn, user_id: int, role: str) -> dict | None:
    """Change one account's role. Returns the account, or None if there is no such id."""
    return conn.execute(
        f"UPDATE users SET role = %s WHERE id = %s RETURNING {USER_COLUMNS}",
        (role, user_id),
    ).fetchone()


# -- the profile: the onboarding questionnaire's answers --------------------------

def get_profile(conn, user_id: int) -> dict:
    """The profile as PUT /me/profile last stored it (contracts/profile.schema.json), {} until then."""
    row = conn.execute("SELECT profile FROM users WHERE id = %s", (user_id,)).fetchone()
    return dict(row["profile"]) if row and row["profile"] else {}


def set_profile(conn, user_id: int, profile: dict, now: datetime) -> None:
    """Replace the profile whole. The first save, whatever it holds, marks the account
    onboarded; `profile_at` is the date the picks count from in the ranking."""
    conn.execute(
        "UPDATE users SET profile = %s, profile_at = %s, onboarded_at = COALESCE(onboarded_at, %s) WHERE id = %s",
        (Jsonb(profile), now, now, user_id),
    )


# -- events as users see them ------------------------------------------------

def event_exists(conn, event_id: int) -> bool:
    return conn.execute("SELECT 1 FROM events WHERE id = %s", (event_id,)).fetchone() is not None


# "Upcoming" means not over yet: an event in progress still counts. An event
# with no end time is treated as over once it starts.
UPCOMING = "COALESCE(e.end_time, e.start_time) >= now()"
# What the feed may show: not hidden by an admin, and not a copy of another event.
VISIBLE = "NOT e.hidden AND e.duplicate_of IS NULL"

# The event's effective tags (`tags_json`) and keywords (`keywords_json`) as
# one JSON array each per row, so a card is built from a single row. Joined
# into every query that returns cards.
CARD_TAGS_JOIN = """
LEFT JOIN LATERAL (
    SELECT json_agg(json_build_object(
               'slug', t.tag_slug, 'kind', t.kind, 'parent', t.parent_slug,
               'auto_primary', t.auto_primary, 'admin_primary', t.admin_primary, 'set_by', t.set_by)
           ORDER BY t.sort_order) AS tags_json
    FROM event_effective_tags t
    WHERE t.event_id = e.id
) tg ON true
LEFT JOIN LATERAL (
    SELECT json_agg(k.keyword_slug ORDER BY k.keyword_slug) AS keywords_json
    FROM event_keywords k
    WHERE k.event_id = e.id
) kw ON true
"""
CARD_TAGS_COLUMNS = "tg.tags_json, kw.keywords_json, gc.going_count"

# Which of the caller's friends are going, for "2 friends going" on a card. The
# friend ids are fetched once per request and passed in, so this is a filter on an
# array rather than a join through friendships for every event. An empty array
# matches nothing, which is the right answer for someone with no friends yet.
CARD_FRIENDS_JOIN = """
LEFT JOIN LATERAL (
    SELECT json_agg(json_build_object('id', fu.id, 'username', fu.username)
                    ORDER BY fu.username) AS friends_going_json
    FROM rsvps fr
    JOIN users fu ON fu.id = fr.user_id
    WHERE fr.event_id = e.id AND fr.status = 'going' AND fr.user_id = ANY(%(friend_ids)s)
) fg ON true
"""
CARD_FRIENDS_COLUMN = "fg.friends_going_json"


def friend_ids(conn, me: int) -> list[int]:
    """The ids of this user's accepted friends, for the card queries' array filter."""
    rows = conn.execute(
        """
        SELECT CASE WHEN user_lo = %(me)s THEN user_hi ELSE user_lo END AS id
        FROM friendships
        WHERE status = 'accepted' AND %(me)s IN (user_lo, user_hi)
        """,
        {"me": me},
    ).fetchall()
    return [r["id"] for r in rows]


# How many people are going, for the headcount on a card. `going` only: an
# `interested` is a maybe, and counting maybes as attendance overstates it.
# The count includes the caller when they are going, because it is a headcount
# of the event, not of other people. Answered from rsvps_event_status_idx
# (migration 0019) rather than by reading the rows.
CARD_GOING_COUNT_JOIN = """
LEFT JOIN LATERAL (
    SELECT count(*) AS going_count
    FROM rsvps g
    WHERE g.event_id = e.id AND g.status = 'going'
) gc ON true
"""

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

# Feed filters. Within one kind the slugs are OR (any of them); kinds are AND.
TAG_FILTER_KINDS = (("category", "categories"), ("subcategory", "subcategories"), ("general", "general_tags"))


def _tag_filter_sql(filters: dict) -> tuple[str, dict]:
    clauses, params = [], {}
    for kind, key in TAG_FILTER_KINDS:
        slugs = [s for s in (filters.get(key) or []) if s]
        if slugs:
            clauses.append(
                f"AND EXISTS (SELECT 1 FROM event_effective_tags t "
                f"WHERE t.event_id = e.id AND t.kind = '{kind}' AND t.tag_slug = ANY(%({key})s))"
            )
            params[key] = slugs
    return " ".join(clauses), params


# The keyset predicate for paging the soonest-first feed. (start_time, id) is compared
# as a tuple, which is exactly the sort order, so it means "strictly after the last row
# of the previous page" with no ambiguity when several events start at the same time.
# Postgres can satisfy it from an index. OFFSET cannot, and OFFSET also skips or
# repeats rows when the underlying set shifts between pages.
AFTER_CURSOR = "AND (e.start_time, e.id) > (%(after_start)s::timestamptz, %(after_id)s)"


def feed_rows(conn, user_id: int, *, limit: int | None = None, after: tuple | None = None,
              **filters) -> list[dict]:
    """Upcoming, visible events this user has not (last) disliked, soonest first, each
    with the user's `rsvp_status`, `liked` and `tags_json`. Optional filters: categories,
    subcategories, general_tags (lists of slugs).

    With `limit`, one page: the rows after `after`, the (start_time, id) of the last row
    the caller already has, fetching one beyond `limit` so the caller can tell whether
    another page exists without a second COUNT query. Without it, every row: the ranked
    feed scores the whole candidate list (app/ranking.py)."""
    where_tags, params = _tag_filter_sql(filters)
    page = ""
    if after is not None:
        page += AFTER_CURSOR
        params["after_start"], params["after_id"] = after
    limit_sql = ""
    if limit is not None:
        limit_sql = "LIMIT %(limit)s"
        params["limit"] = limit + 1
    sql = f"""
    SELECT e.*, COALESCE(r.status, 'none') AS rsvp_status, {CARD_TAGS_COLUMNS}, {CARD_FRIENDS_COLUMN}, {LIKED}
    FROM events_effective e
    LEFT JOIN rsvps r ON r.event_id = e.id AND r.user_id = %(user_id)s
    {CARD_TAGS_JOIN}
    {CARD_GOING_COUNT_JOIN}
    {CARD_FRIENDS_JOIN}
    WHERE {UPCOMING} AND {VISIBLE}
      -- Hidden while the user's latest signal about it is a dislike, so undoing Not for
      -- me (a like or skip after it) brings it back.
      AND COALESCE((
          SELECT i.action FROM interactions i
          WHERE i.user_id = %(user_id)s AND i.event_id = e.id
          ORDER BY i.created_at DESC, i.id DESC
          LIMIT 1
      ), '') <> 'dislike'
      {where_tags}
      {page}
    ORDER BY e.start_time, e.id
    {limit_sql}
    """
    return conn.execute(
        sql, {"user_id": user_id, "friend_ids": friend_ids(conn, user_id), **params}
    ).fetchall()


# A saved event stays on the list even if an admin later marks it a duplicate
# (the user chose that row); a hidden one does not.
MY_RSVPS_SQL = f"""
SELECT e.*, r.status AS rsvp_status, {CARD_TAGS_COLUMNS}, {CARD_FRIENDS_COLUMN}, {LIKED}
FROM rsvps r
JOIN events_effective e ON e.id = r.event_id
{CARD_TAGS_JOIN}
{CARD_GOING_COUNT_JOIN}
{CARD_FRIENDS_JOIN}
WHERE r.user_id = %(user_id)s AND {UPCOMING} AND NOT e.hidden
ORDER BY e.start_time, e.id
"""


def my_rsvp_rows(conn, user_id: int) -> list[dict]:
    """This user's saved events that are not over yet, both statuses, soonest first."""
    return conn.execute(
        MY_RSVPS_SQL, {"user_id": user_id, "friend_ids": friend_ids(conn, user_id)}
    ).fetchall()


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
       {CARD_TAGS_COLUMNS},
       raw.enriched_at, raw.enriched_model,
       (SELECT json_agg(json_build_object('slug', o.tag_slug, 'action', o.action, 'is_primary', o.is_primary))
        FROM event_tag_overrides o WHERE o.event_id = e.id) AS tag_overrides_json,
       (SELECT count(*) FROM interactions i WHERE i.event_id = e.id AND i.action = 'like') AS likes,
       (SELECT count(*) FROM interactions i WHERE i.event_id = e.id AND i.action = 'dislike') AS dislikes,
       (SELECT count(*) FROM rsvps r WHERE r.event_id = e.id) AS rsvps,
       count(*) OVER () AS total
FROM events_effective e
JOIN events raw ON raw.id = e.id
{CARD_TAGS_JOIN}
{CARD_GOING_COUNT_JOIN}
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


# -- tags -----------------------------------------------------------------------

def tag_index(conn) -> dict[str, dict]:
    """The active taxonomy as {slug: row}, for validating slugs and finding parents."""
    rows = conn.execute(
        "SELECT slug, kind, label, parent_slug, tag_group, sort_order FROM tags WHERE active"
    ).fetchall()
    return {r["slug"]: r for r in rows}


def list_tags(conn) -> list[dict]:
    """Every active tag in display order."""
    return conn.execute(
        "SELECT slug, kind, label, description, parent_slug, tag_group, assigned_by, fallback, sort_order "
        "FROM tags WHERE active ORDER BY sort_order"
    ).fetchall()


TAG_COUNTS_SQL = f"""
SELECT t.tag_slug, count(*) AS n
FROM event_effective_tags t
JOIN events_effective e ON e.id = t.event_id
WHERE {UPCOMING} AND {VISIBLE}
GROUP BY t.tag_slug
"""


def tag_counts(conn) -> dict[str, int]:
    """Upcoming, visible events per tag slug. Tags with no events are absent."""
    return {r["tag_slug"]: int(r["n"]) for r in conn.execute(TAG_COUNTS_SQL).fetchall()}


def automatic_tags(conn, event_id: int) -> dict[str, bool]:
    """The rule/classifier assignment for one event: {slug: is_primary}. Overrides excluded."""
    rows = conn.execute("SELECT tag_slug, is_primary FROM event_tags WHERE event_id = %s", (event_id,)).fetchall()
    return {r["tag_slug"]: bool(r["is_primary"]) for r in rows}


def set_tag_overrides(conn, event_id: int, adds: list[tuple[str, bool]], removes: list[str],
                      admin_user_id: int | None) -> None:
    """Replace an event's tag overrides. `adds` are (slug, is_primary) pairs."""
    conn.execute("DELETE FROM event_tag_overrides WHERE event_id = %s", (event_id,))
    conn.cursor().executemany(
        "INSERT INTO event_tag_overrides (event_id, tag_slug, action, is_primary, admin_user_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        [(event_id, slug, "add", primary, admin_user_id) for slug, primary in adds]
        + [(event_id, slug, "remove", False, admin_user_id) for slug in removes],
    )
    conn.execute("UPDATE events SET admin_updated_at = now() WHERE id = %s", (event_id,))


# -- friendships ----------------------------------------------------------------------
#
# One row per pair, user_lo always the smaller id (migration 0020). `pair()` is the only
# place that ordering is decided, so every query below can treat a friendship as one row.

def pair(a: int, b: int) -> tuple[int, int]:
    """The canonical (lo, hi) for two user ids."""
    return (a, b) if a < b else (b, a)


FRIEND_COLUMNS = "u.id, u.username"


def friendship(conn, me: int, other: int) -> dict | None:
    """The row between two users, whichever of them asked, or None."""
    lo, hi = pair(me, other)
    return conn.execute(
        "SELECT user_lo, user_hi, requested_by, status FROM friendships WHERE user_lo = %s AND user_hi = %s",
        (lo, hi),
    ).fetchone()


def request_friendship(conn, me: int, other: int) -> str:
    """Ask to be friends, or accept if they already asked. Returns the resulting status.

    Raises ValueError when there is nothing to do (already friends, or already
    waiting on them). One statement per outcome, so two simultaneous requests
    between the same pair cannot both insert: the primary key stops the loser,
    which then reads the row and accepts instead.
    """
    lo, hi = pair(me, other)
    existing = friendship(conn, me, other)
    if existing is None:
        try:
            # A savepoint, so a lost race rolls back only the INSERT: without it the
            # failed statement aborts the whole transaction and the read below fails.
            with conn.transaction():
                conn.execute(
                    "INSERT INTO friendships (user_lo, user_hi, requested_by, status) VALUES (%s, %s, %s, 'pending')",
                    (lo, hi, me),
                )
            return "pending"
        except psycopg.errors.UniqueViolation:
            existing = friendship(conn, me, other)  # they asked at the same moment
    if existing["status"] == "accepted":
        raise ValueError("already friends")
    if existing["requested_by"] == me:
        raise ValueError("already asked")
    conn.execute(
        "UPDATE friendships SET status = 'accepted', responded_at = now() WHERE user_lo = %s AND user_hi = %s",
        (lo, hi),
    )
    return "accepted"


def remove_friendship(conn, me: int, other: int) -> bool:
    """Unfriend, decline or cancel -- all the same row going away. True if there was one."""
    lo, hi = pair(me, other)
    row = conn.execute(
        "DELETE FROM friendships WHERE user_lo = %s AND user_hi = %s RETURNING user_lo",
        (lo, hi),
    ).fetchone()
    return row is not None


def list_friends(conn, me: int) -> list[dict]:
    """Accepted friends, by username. The other side of each row, whichever column it is."""
    return conn.execute(
        f"""
        SELECT {FRIEND_COLUMNS}
        FROM friendships f
        JOIN users u ON u.id = CASE WHEN f.user_lo = %(me)s THEN f.user_hi ELSE f.user_lo END
        WHERE f.status = 'accepted' AND %(me)s IN (f.user_lo, f.user_hi)
        ORDER BY u.username
        """,
        {"me": me},
    ).fetchall()


def list_requests(conn, me: int) -> list[dict]:
    """Pending requests either way, with which direction each one is."""
    return conn.execute(
        f"""
        SELECT {FRIEND_COLUMNS},
               CASE WHEN f.requested_by = %(me)s THEN 'outgoing' ELSE 'incoming' END AS direction,
               f.created_at
        FROM friendships f
        JOIN users u ON u.id = CASE WHEN f.user_lo = %(me)s THEN f.user_hi ELSE f.user_lo END
        WHERE f.status = 'pending' AND %(me)s IN (f.user_lo, f.user_hi)
        ORDER BY f.created_at DESC
        """,
        {"me": me},
    ).fetchall()


def search_users(conn, me: int, query: str, limit: int = 20) -> list[dict]:
    """Accounts whose username starts with `query`, never the caller, with how we stand.

    Prefix-matched rather than substring: a username is an identifier people type,
    and a prefix match can use the unique index instead of scanning every row.
    """
    return conn.execute(
        f"""
        SELECT {FRIEND_COLUMNS},
               COALESCE(f.status, 'none') AS friendship,
               CASE WHEN f.requested_by = %(me)s THEN 'outgoing'
                    WHEN f.requested_by IS NOT NULL THEN 'incoming' END AS direction
        FROM users u
        LEFT JOIN friendships f
               ON f.user_lo = least(u.id, %(me)s) AND f.user_hi = greatest(u.id, %(me)s)
        WHERE u.id <> %(me)s AND u.username LIKE %(prefix)s
        ORDER BY u.username
        LIMIT %(limit)s
        """,
        # `_` is legal in a username but a LIKE wildcard, so "bob_" would match "bobby".
        {"me": me, "prefix": query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",
         "limit": limit},
    ).fetchall()
