"""Rule-based tags: everything code can decide about an event without a model.

Runs for every event at ingest, again when an admin edits an event's fields,
and from the command line to backfill:

    python -m app.tagging            rules for events that have no tags yet
    python -m app.tagging --all      rules for every event: after these rules change
                                     (as when morning and afternoon arrived), each event's
                                     rule rows are rewritten from scratch

Inputs are the event as users see it (events_effective: an admin's field
overrides included) and the extractor's hints: its `category` guess and its
`tags` array, which carries the source's own labels ("Exhibitions",
"Colloquia / Seminar / Lecture", slugified) and the logistics flags the
parsers derive (`free`, `virtual`, `registration-required`, ...).

Outputs are rows in event_tags with set_by = 'rule':

    category       the hint, or the parent of a mapped subcategory when the
                   hint is missing or "other"; a second category when a mapped
                   subcategory belongs elsewhere
    subcategory    only from source labels that settle it (HINT_SUBCATEGORY)
    general        logistics flags one-to-one, plus timing from the clock
                   (timing_tags: all-day or morning/afternoon/evening, weekend,
                   multi-day), the tags no model is ever asked for

The classifier (set_by = 'llm') owns category and subcategory once it has
run: the rules then leave those two kinds alone and only refresh general
tags. Admin overrides live in event_tag_overrides and are never touched here.
"""
from __future__ import annotations

import argparse
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Every current source is in Boston. timestamptz columns come back in the
# session's zone, so "evening" and "weekend" are judged in this one.
LOCAL_TZ = ZoneInfo(os.environ.get("EVENTS_TIMEZONE", "America/New_York"))

# Extractor category hint -> taxonomy category.
HINT_CATEGORY = {"career": "career", "academic": "academic", "social": "social", "other": "other"}

# Extractor flags (already slugified by the extractor's normalize.clean_tags) -> general tags.
HINT_GENERAL = {
    slug: slug for slug in (
        "free", "ticketed", "registration-required", "walk-in", "harvard-id-required",
        "in-person", "virtual", "hybrid", "all-day",
    )
}
HINT_GENERAL.update({"online": "virtual", "in-person-only": "in-person", "sold-out": "ticketed"})

# Source labels and extractor keywords that settle a subcategory on their own.
# Localist event types (SEAS, HBS), Gazette classifications, LibCal categories,
# and the fixture tags were the inputs. Anything ambiguous is left to the model.
HINT_SUBCATEGORY = {
    # career
    "career-fair": "career-fair", "career-fairs": "career-fair", "job-fair": "career-fair",
    "info-session": "info-session", "information-session": "info-session", "employer-info-session": "info-session",
    "networking": "networking", "coffee-chat": "networking",
    "mock-interview": "interview-prep", "mock-interviews": "interview-prep", "interview-prep": "interview-prep",
    "case-interview": "interview-prep",
    "resume": "career-skills", "resume-workshop": "career-skills", "cover-letter": "career-skills",
    "entrepreneurship": "entrepreneurship", "startups": "entrepreneurship", "startup": "entrepreneurship",
    "pitch": "entrepreneurship", "venture": "entrepreneurship",
    "grad-school": "grad-school", "graduate-school": "grad-school",
    "fellowship": "fellowships-funding", "fellowships": "fellowships-funding", "scholarships": "fellowships-funding",
    # academic
    "lecture": "lecture", "lectures": "lecture", "keynote": "lecture",
    "colloquia-seminar-lecture": "seminar-colloquium", "seminar": "seminar-colloquium", "seminars": "seminar-colloquium",
    "colloquium": "seminar-colloquium", "colloquia": "seminar-colloquium",
    "conference": "conference-symposium", "conferences": "conference-symposium", "symposium": "conference-symposium",
    "panel": "panel-discussion", "panel-discussion": "panel-discussion",
    "training-workshop": "workshop-training", "classes-workshops": "workshop-training", "workshop": "workshop-training",
    "workshops": "workshop-training", "training": "workshop-training", "class": "workshop-training",
    "reading-group": "reading-group", "journal-club": "reading-group",
    "thesis-defense": "thesis-defense", "dissertation-defense": "thesis-defense", "defense": "thesis-defense",
    "book-talk": "book-talk", "author-talk": "book-talk",
    "office-hours": "office-hours",
    # social
    "party": "party-mixer", "mixer": "party-mixer", "reception": "party-mixer", "happy-hour": "party-mixer",
    "trivia": "games-trivia", "game-night": "games-trivia", "games": "games-trivia",
    "festival": "festival-celebration", "celebration": "festival-celebration",
    "support-social": "student-org",
    # arts
    "exhibitions": "exhibition", "exhibition": "exhibition", "exhibit": "exhibition",
    "film": "film-screening", "films": "film-screening", "screening": "film-screening", "film-screening": "film-screening",
    "music": "music-concert", "concert": "music-concert", "concerts": "music-concert",
    "dance": "theater-dance", "theater": "theater-dance", "theatre": "theater-dance", "performance": "theater-dance",
    "comedy": "comedy-open-mic", "open-mic": "comedy-open-mic", "improv": "comedy-open-mic",
    "poetry": "literary-reading", "reading": "literary-reading", "readings": "literary-reading",
    "tour": "tour", "tours": "tour", "guided-tour": "tour",
    # wellness
    "yoga": "fitness-class", "fitness": "fitness-class", "run-club": "fitness-class",
    "sports": "sports-game", "athletics": "sports-game", "intramural": "sports-game",
    "hike": "outdoor-recreation", "hiking": "outdoor-recreation", "outdoors": "outdoor-recreation",
    "mental-health-wellness": "mental-health", "mental-health": "mental-health", "mindfulness": "mental-health",
    "wellness": "mental-health",
    # community
    "volunteering": "volunteering-service", "volunteer": "volunteering-service", "service": "volunteering-service",
    "community-service": "volunteering-service",
    "rally": "activism-advocacy", "activism": "activism-advocacy", "teach-in": "activism-advocacy",
    "politics": "politics-policy", "policy": "politics-policy", "election": "politics-policy",
    "town-hall": "governance-town-hall", "student-government": "governance-town-hall",
    "religion": "religious-spiritual", "religious": "religious-spiritual", "worship": "religious-spiritual",
    "diversity-and-inclusion": "diversity-inclusion", "diversity-inclusion": "diversity-inclusion", "dei": "diversity-inclusion",
    "open-house": "orientation-open-house", "orientation": "orientation-open-house", "resource-fair": "orientation-open-house",
}

# The time of day an event starts, judged in LOCAL_TZ: morning before noon, afternoon
# from noon, evening from 17:00 (the taxonomy's descriptions of the three tags).
NOON_HOUR = 12
EVENING_HOUR = 17
MULTI_DAY = timedelta(hours=24)


@dataclass
class RuleTags:
    primary: str                         # always set; "other" when nothing better
    categories: list[str]                # primary first, at most one more
    subcategories: list[str] = field(default_factory=list)
    general: list[str] = field(default_factory=list)


def _unique(items) -> list:
    out = []
    for item in items:
        if item is not None and item not in out:
            out.append(item)
    return out


def _as_datetime(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def timing_tags(start: datetime, end: datetime | None, *, all_day: bool) -> list[str]:
    """The clock's tags. An event listed with a date but no time is `all-day` and has no
    time of day; any other is `morning`, `afternoon` or `evening` by its local start
    hour. Then `weekend` for a Saturday or Sunday start and `multi-day` for more than a
    day between start and end. Time-of-day preferences, stated in the profile or learned
    from what a user saves, are tastes for these tags: there is nothing else to read."""
    local = start.astimezone(LOCAL_TZ)
    tags = []
    if all_day:
        tags.append("all-day")
    elif local.hour < NOON_HOUR:
        tags.append("morning")
    elif local.hour < EVENING_HOUR:
        tags.append("afternoon")
    else:
        tags.append("evening")
    if local.weekday() >= 5:
        tags.append("weekend")
    if end is not None and end - start > MULTI_DAY:
        tags.append("multi-day")
    return tags


def rule_tags(*, category_hint: str | None, hints: list[str], start, end, known: dict[str, dict]) -> RuleTags:
    """Decide the rule tags for one event.

    `known` is the active taxonomy as {slug: {"kind", "parent_slug", ...}}
    (db.tag_index). Slugs this module maps to but the taxonomy no longer has
    are dropped, so an edit to taxonomy.json cannot break ingest.
    """
    hints = [str(h).strip().lower() for h in (hints or [])]
    start, end = _as_datetime(start), _as_datetime(end)

    general = _unique(HINT_GENERAL.get(h) for h in hints)
    general += [t for t in timing_tags(start, end, all_day="all-day" in general) if t not in general]

    subcategories = [s for s in _unique(HINT_SUBCATEGORY.get(h) for h in hints) if s in known]

    categories = []
    primary = HINT_CATEGORY.get((category_hint or "").lower())
    if primary and primary != "other" and primary in known:
        categories.append(primary)
    for sub in subcategories:
        parent = known[sub]["parent_slug"]
        if parent in known and parent not in categories:
            categories.append(parent)
    if not categories:
        categories = ["other"]
    categories = categories[:2]
    subcategories = [s for s in subcategories if known[s]["parent_slug"] in categories][:3]

    return RuleTags(
        primary=categories[0],
        categories=categories,
        subcategories=subcategories,
        general=[g for g in general if g in known],
    )


# -- writing them ------------------------------------------------------------

EFFECTIVE_INPUTS_SQL = """
SELECT e.id, e.category, e.tags, e.start_time, e.end_time
FROM events_effective e
WHERE e.id = %s
"""

LLM_OWNS_TOPICS_SQL = """
SELECT 1
FROM event_tags et JOIN tags t ON t.slug = et.tag_slug
WHERE et.event_id = %s AND et.set_by = 'llm' AND t.kind IN ('category', 'subcategory')
LIMIT 1
"""


def apply_rules(conn, event_id: int, known: dict[str, dict]) -> RuleTags | None:
    """Rewrite one event's rule-set tags from its effective fields.

    Deletes the previous 'rule' rows and inserts the new ones. 'llm' rows are
    left alone, and if the classifier has set a category or subcategory the
    rules do not insert their own (the model had more to go on). Returns
    what was decided, or None if the event does not exist.
    """
    row = conn.execute(EFFECTIVE_INPUTS_SQL, (event_id,)).fetchone()
    if row is None:
        return None
    decided = rule_tags(category_hint=row["category"], hints=list(row["tags"] or []),
                        start=row["start_time"], end=row["end_time"], known=known)

    conn.execute("DELETE FROM event_tags WHERE event_id = %s AND set_by = 'rule'", (event_id,))
    llm_owns_topics = conn.execute(LLM_OWNS_TOPICS_SQL, (event_id,)).fetchone() is not None

    rows = []
    if not llm_owns_topics:
        rows += [(event_id, slug, "rule", i == 0) for i, slug in enumerate(decided.categories)]
        rows += [(event_id, slug, "rule", False) for slug in decided.subcategories]
    rows += [(event_id, slug, "rule", False) for slug in decided.general]
    # DO NOTHING: a general tag the classifier already set stays the classifier's.
    conn.cursor().executemany(
        "INSERT INTO event_tags (event_id, tag_slug, set_by, is_primary) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (event_id, tag_slug) DO NOTHING",
        rows,
    )
    return decided


def backfill(conn, known: dict[str, dict], *, only_untagged: bool = True) -> int:
    """Apply the rules to every event (or only those with no tags at all). Returns how many."""
    sql = "SELECT e.id FROM events e"
    if only_untagged:
        sql += " WHERE NOT EXISTS (SELECT 1 FROM event_tags t WHERE t.event_id = e.id)"
    ids = [r["id"] for r in conn.execute(sql + " ORDER BY e.id").fetchall()]
    for event_id in ids:
        apply_rules(conn, event_id, known)
    return len(ids)


def main(argv: list[str] | None = None) -> int:
    from . import db, taxonomy  # noqa: PLC0415  (needs DATABASE_URL; kept out of the import path of the rules)

    parser = argparse.ArgumentParser(description="Apply the rule-based tags.")
    parser.add_argument("--all", action="store_true",
                        help="every event, not only those with no tags yet (after a change to these rules)")
    args = parser.parse_args(argv)
    with db.connect() as conn:
        # The rules only write tags the table knows, and the table learns the file's new
        # tags when the backend starts. Synced here as well, so a backfill run right after
        # a taxonomy change (version 2's morning and afternoon) cannot silently skip them.
        taxonomy.sync(conn)
        count = backfill(conn, db.tag_index(conn), only_untagged=not args.all)
    print(f"rule tags applied to {count} event(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
