"""The open keyword vocabulary: normalization, the alias and blocklist layers, and the admin tools.

The model proposes keywords as free text. Before one reaches the keywords
table it goes through, cheapest first:

1. normalize(): lowercase, ASCII, hyphenated, articles stripped, 40 chars.
   "The Machine Learning" and "machine-learning" become one slug.
2. The blocklist: words that describe every event or duplicate the
   taxonomy ("event", "harvard", "free", years).
3. resolve(): the alias table (filled by admin merges) and merged_into
   chains, so a retired spelling lands on its replacement; banned keywords
   resolve to nothing.

Later, per docs/decisions/0002-tagging.md: embed new keywords and merge near
neighbours automatically. That needs pgvector and a threshold chosen on a
labelled sample, so it is not here yet.
"""
from __future__ import annotations

import re
import unicodedata

MAX_LEN = 40
MERGE_CHAIN_LIMIT = 5

BLOCKLIST = {
    "event", "events", "harvard", "harvard-university", "university", "college", "campus",
    "student", "students", "talk", "talks", "session", "sessions", "meeting", "program",
    "free", "online", "virtual", "in-person", "hybrid", "zoom", "registration", "rsvp",
    "tbd", "tba", "n-a", "none", "null", "misc", "other", "general",
}
_ARTICLES = ("the-", "a-", "an-")
_YEAR = re.compile(r"^(19|20)\d\d$")


def normalize(text) -> str | None:
    """A keyword as the model wrote it -> its slug, or None if it is not worth keeping."""
    if text is None:
        return None
    value = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    value = value.lower().replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    for article in _ARTICLES:
        if value.startswith(article):
            value = value[len(article):]
    value = value[:MAX_LEN].strip("-")
    if len(value) < 2 or value.isdigit() or _YEAR.match(value) or value in BLOCKLIST:
        return None
    return value


def label_for(slug: str) -> str:
    return slug.replace("-", " ")


def resolve(conn, slugs: list[str]) -> dict[str, str | None]:
    """Each slug -> the slug to store instead (itself, an alias target, or the end
    of a merged_into chain), or None if it ends on a banned keyword."""
    if not slugs:
        return {}
    aliases = {
        r["alias"]: r["keyword_slug"]
        for r in conn.execute("SELECT alias, keyword_slug FROM keyword_aliases WHERE alias = ANY(%s)", (slugs,)).fetchall()
    }
    out: dict[str, str | None] = {}
    for slug in slugs:
        current = aliases.get(slug, slug)
        for _ in range(MERGE_CHAIN_LIMIT):
            row = conn.execute("SELECT merged_into, banned FROM keywords WHERE slug = %s", (current,)).fetchone()
            if row is None or (row["merged_into"] is None and not row["banned"]):
                break
            if row["banned"]:
                current = None
                break
            current = row["merged_into"]
        out[slug] = current
    return out


def ensure(conn, slugs: list[str]) -> None:
    """Create any keyword rows that do not exist yet."""
    conn.cursor().executemany(
        "INSERT INTO keywords (slug, label) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
        [(slug, label_for(slug)) for slug in slugs],
    )


def recount(conn, slugs: list[str]) -> None:
    if slugs:
        conn.execute(
            "UPDATE keywords k SET usage_count = (SELECT count(*) FROM event_keywords ek WHERE ek.keyword_slug = k.slug) "
            "WHERE k.slug = ANY(%s)",
            (slugs,),
        )


def link(conn, event_id: int, slugs: list[str], *, set_by: str = "llm", confidence: float | None = None) -> None:
    """Replace the event's keywords set by `set_by` with `slugs` (already normalized and resolved)."""
    previous = [r["keyword_slug"] for r in conn.execute(
        "SELECT keyword_slug FROM event_keywords WHERE event_id = %s AND set_by = %s", (event_id, set_by)).fetchall()]
    conn.execute("DELETE FROM event_keywords WHERE event_id = %s AND set_by = %s", (event_id, set_by))
    ensure(conn, slugs)
    conn.cursor().executemany(
        "INSERT INTO event_keywords (event_id, keyword_slug, set_by, confidence) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (event_id, keyword_slug) DO NOTHING",
        [(event_id, slug, set_by, confidence) for slug in slugs],
    )
    recount(conn, list({*previous, *slugs}))


def top(conn, limit: int) -> list[str]:
    """The most-used live keywords, for the prompt's "reuse these" list."""
    rows = conn.execute(
        "SELECT slug FROM keywords WHERE NOT banned AND merged_into IS NULL AND usage_count > 0 "
        "ORDER BY usage_count DESC, slug LIMIT %s",
        (limit,),
    ).fetchall()
    return [r["slug"] for r in rows]


# -- admin ------------------------------------------------------------------

def get(conn, slug: str) -> dict | None:
    return conn.execute(
        "SELECT slug, label, usage_count, merged_into, banned, created_at FROM keywords WHERE slug = %s", (slug,)
    ).fetchone()


def list_keywords(conn, *, q: str | None = None, include_retired: bool = False, limit: int = 100) -> list[dict]:
    """Most used first. Retired means merged away or banned."""
    sql = "SELECT slug, label, usage_count, merged_into, banned, created_at FROM keywords WHERE true"
    params: list = []
    if q:
        sql += " AND slug ILIKE '%%' || %s || '%%'"
        params.append(q)
    if not include_retired:
        sql += " AND NOT banned AND merged_into IS NULL"
    sql += " ORDER BY usage_count DESC, slug LIMIT %s"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def merge(conn, slug: str, into: str) -> None:
    """Fold `slug` into `into`: move its event links, record the alias, mark it merged."""
    conn.execute(
        "INSERT INTO event_keywords (event_id, keyword_slug, set_by, confidence) "
        "SELECT event_id, %s, set_by, confidence FROM event_keywords WHERE keyword_slug = %s "
        "ON CONFLICT (event_id, keyword_slug) DO NOTHING",
        (into, slug),
    )
    conn.execute("DELETE FROM event_keywords WHERE keyword_slug = %s", (slug,))
    conn.execute(
        "INSERT INTO keyword_aliases (alias, keyword_slug) VALUES (%s, %s) "
        "ON CONFLICT (alias) DO UPDATE SET keyword_slug = EXCLUDED.keyword_slug",
        (slug, into),
    )
    # Anything that pointed at the old slug now points at the new one, so chains stay short.
    conn.execute("UPDATE keyword_aliases SET keyword_slug = %s WHERE keyword_slug = %s", (into, slug))
    conn.execute("UPDATE keywords SET merged_into = %s WHERE merged_into = %s", (into, slug))
    conn.execute("UPDATE keywords SET merged_into = %s, usage_count = 0 WHERE slug = %s", (into, slug))
    recount(conn, [into])


def set_banned(conn, slug: str, banned: bool) -> None:
    conn.execute("UPDATE keywords SET banned = %s WHERE slug = %s", (banned, slug))
    if banned:
        conn.execute("DELETE FROM event_keywords WHERE keyword_slug = %s", (slug,))
        recount(conn, [slug])
