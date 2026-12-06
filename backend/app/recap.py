"""The monthly recap (GET /me/recap): one month, or one year, of a user's Yardbird, for the
Recap page (frontend/src/pages/Recap.jsx), which plays it as a story and then lays it out
as a report. A month's recap is "ready" when the month ends; the current month reads
"so far", so a user can watch it fill up and chase its badges.

What counts as going. Yardbird has no check-in, so an event the user said I'll go to (a
Going RSVP) that has started counts as one they went to: `went`. A Maybe or a heart on an
event in the period is `eyed` (they had their eye on it), never attendance. The page says
so in its footnote.

What it reads, all on request: no table of its own, no model call.
  - The events they went to (db.went_rows: cards, so the same tags, places and friends
    going as every list), for the counts, the map, the topics, the clock and the calendar.
  - Every user's Going count in the period, for "busier than N% of students", shown only
    with RANK_MIN_POPULATION users or more (everyone who had used the app by then).
  - Their decisions in the period (hearts, Not for me) and the events that crossed their
    screen (any signal in the event_signals log, or a decision).
  - The categories of the events they went to before the period, for "first time" topics.
  - Their upcoming feed, for next month's goal and three picks: Pecking Order's
    score_rows, the hook the assistant uses, so the picks are the feed's own.

The words live here rather than in the page (the bird, the badges, the rhythm's label),
so a monthly email could later say the same things.

Times are judged in the events' zone (tagging.LOCAL_TZ, America/New_York): a month is its
local calendar month, and "evening" starts at 5 PM there.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import db, ranking
from .tagging import LOCAL_TZ

# Below this many users who had used the app by the period's end, a percentile says more
# about the test accounts than about the user, so the recap leaves it out.
RANK_MIN_POPULATION = 10
# Time spent at an event: its length, unless it has none or runs longer than this (an
# all-day listing, an exhibition open for weeks), when it counts DEFAULT_EVENT_HOURS.
MAX_EVENT_HOURS = 6
DEFAULT_EVENT_HOURS = 1.5
# Fewer events than this and the bird has not hatched yet (persona "hatchling").
HATCH_EVENTS = 3
# Next month: picks from the coming three weeks; plans counted over the coming month.
NEXT_PICK_DAYS = 21
NEXT_PLAN_DAYS = 30
NEXT_PICKS = 3
# How much of each list the page gets.
TOP_PLACES = 8
TOP_SUBCATEGORIES = 5
TOP_KEYWORDS = 10
TOP_FRIENDS = 5
# How far back the period picker reaches.
PERIOD_MONTHS = 24
FIRST_YEAR = 2020

# Where campus is: the Yard for "farthest", and Allston's centre (the Science and
# Engineering Complex, HBS) for the two banks of the Charles. A place closer to Allston
# than to the Yard, and south of RIVER_LAT (which keeps the Kennedy School and the river
# houses on the Cambridge side), is across the river. One over BEYOND_KM from the Yard
# (Longwood, downtown) is on neither bank.
HARVARD_YARD = (42.3744, -71.1169)
ALLSTON = (42.3650, -71.1235)
RIVER_LAT = 42.3700
BEYOND_KM = 2.5
EARTH_KM = 6371.0088

MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DAYPARTS = ("morning", "afternoon", "evening")
EVENING_HOUR = 17      # an evening event starts at 5 PM or later
EARLY_HOUR = 11        # an early one before 11 AM


# -- periods -------------------------------------------------------------------------------

_MONTH = re.compile(r"(\d{4})-(\d{2})")
_YEAR = re.compile(r"(\d{4})")


@dataclass(frozen=True)
class Period:
    """One month ("2026-11") or one year ("2026"), from local midnight to local midnight."""
    key: str
    kind: str          # "month" or "year"
    start: datetime
    end: datetime

    @property
    def name(self) -> str:
        """What the story calls it: "November", or "2026"."""
        return MONTH_NAMES[self.start.month - 1] if self.kind == "month" else str(self.start.year)

    @property
    def label(self) -> str:
        """"November 2026", or "2026"."""
        return f"{self.name} {self.start.year}" if self.kind == "month" else self.name

    def previous(self) -> Period:
        if self.kind == "year":
            return year(self.start.year - 1)
        if self.start.month == 1:
            return month(self.start.year - 1, 12)
        return month(self.start.year, self.start.month - 1)

    def as_json(self, now: datetime) -> dict:
        return {"key": self.key, "kind": self.kind, "name": self.name, "label": self.label,
                "start": self.start.isoformat(), "end": self.end.isoformat(), "complete": self.end <= now}


def month(y: int, m: int) -> Period:
    start = datetime(y, m, 1, tzinfo=LOCAL_TZ)
    end = datetime(y + m // 12, m % 12 + 1, 1, tzinfo=LOCAL_TZ)
    return Period(f"{y:04d}-{m:02d}", "month", start, end)


def year(y: int) -> Period:
    return Period(f"{y:04d}", "year", datetime(y, 1, 1, tzinfo=LOCAL_TZ), datetime(y + 1, 1, 1, tzinfo=LOCAL_TZ))


def parse_period(text: str | None, now: datetime, joined: datetime | None = None) -> Period:
    """The period a request names: "YYYY-MM" or "YYYY", or nothing for the month that ended
    last (the recap that is ready), or this month for an account made after last month
    ended, which has nothing before it. ValueError, worded for the user, for anything else,
    or for a period that has not started yet."""
    local = now.astimezone(LOCAL_TZ)
    if not text:
        this_month = month(local.year, local.month)
        last_month = this_month.previous()
        return this_month if joined is not None and joined >= last_month.end else last_month
    if match := _MONTH.fullmatch(text):
        y, m = int(match[1]), int(match[2])
        if not 1 <= m <= 12:
            raise ValueError("period must be a month (YYYY-MM) or a year (YYYY)")
        chosen = month(y, m)
    elif match := _YEAR.fullmatch(text):
        chosen = year(int(match[1]))
    else:
        raise ValueError("period must be a month (YYYY-MM) or a year (YYYY)")
    if chosen.start.year < FIRST_YEAR:
        raise ValueError(f"Yardbird has no recaps before {FIRST_YEAR}")
    if chosen.start > now:
        raise ValueError("That period hasn't started yet")
    return chosen


# -- places ----------------------------------------------------------------------------------

def km_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The great-circle distance between two (lat, lng) points, in km: as the bird flies."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(h))


def bank(point: tuple[float, float]) -> str | None:
    """Which bank of the Charles a place is on: 'cambridge' or 'allston', or None for a
    place farther afield than campus."""
    if km_between(point, HARVARD_YARD) > BEYOND_KM:
        return None
    across = point[0] < RIVER_LAT and km_between(point, ALLSTON) < km_between(point, HARVARD_YARD)
    return "allston" if across else "cambridge"


def point_of(row: dict) -> tuple[float, float] | None:
    """The event's coordinates (extractor/geocode.py), or None for an online event or a
    place nobody could pin."""
    lat, lng = row.get("location_lat"), row.get("location_lng")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return (float(lat), float(lng))
    return None


def places(rows: list[dict]) -> list[dict]:
    """Where they went: one entry per spot (coordinates to about 10 m), named after the
    first event there, most visited first, then in the order first visited."""
    spots: dict[tuple[float, float], dict] = {}
    for order, row in enumerate(rows):
        point = point_of(row)
        if point is None:
            continue
        key = (round(point[0], 4), round(point[1], 4))
        spot = spots.setdefault(key, {"name": row.get("location_name") or "A place on campus",
                                      "lat": point[0], "lng": point[1], "count": 0, "first": order})
        spot["count"] += 1
    ordered = sorted(spots.values(), key=lambda s: (-s["count"], s["first"]))
    return [{k: s[k] for k in ("name", "lat", "lng", "count")} for s in ordered]


def path_km(rows: list[dict]) -> float:
    """From each mapped event to the next, in the order they happened, in a straight line:
    the length of the flight path the map draws."""
    points = [p for p in map(point_of, rows) if p is not None]
    return sum(km_between(a, b) for a, b in zip(points, points[1:]))


# -- time ------------------------------------------------------------------------------------

def general_tags(row: dict) -> set[str]:
    return {t["slug"] for t in (row.get("tags_json") or []) if t.get("kind") == "general"}


def local_start(row: dict) -> datetime:
    return row["start_time"].astimezone(LOCAL_TZ)


def is_timed(row: dict) -> bool:
    """False for an event with no time of day of its own: all-day, multi-day, or starting
    at midnight (the Gazette's all-day convention). Those stay off the clock."""
    if {"all-day", "multi-day"} & general_tags(row):
        return False
    start = local_start(row)
    return (start.hour, start.minute) != (0, 0)


def daypart(hour: int) -> str:
    return "morning" if hour < 12 else "afternoon" if hour < EVENING_HOUR else "evening"


def hours_at(row: dict) -> float:
    """Hours spent at an event: its length, or DEFAULT_EVENT_HOURS when it has no end or
    runs longer than MAX_EVENT_HOURS."""
    start, end = row["start_time"], row.get("end_time")
    if end is not None and timedelta(0) < end - start <= timedelta(hours=MAX_EVENT_HOURS):
        return (end - start).total_seconds() / 3600
    return DEFAULT_EVENT_HOURS


def rhythm(rows: list[dict]) -> dict:
    """When they went: a 24-hour clock of start times, the days of the week, a week-by-
    daypart grid, and a label for the pattern. Untimed events count on their weekday only."""
    hours, weekdays = [0] * 24, [0] * 7
    grid = [[0] * len(DAYPARTS) for _ in WEEKDAYS]
    parts: Counter = Counter()
    for row in rows:
        start = local_start(row)
        weekdays[start.weekday()] += 1
        if not is_timed(row):
            continue
        part = daypart(start.hour)
        hours[start.hour] += 1
        parts[part] += 1
        grid[start.weekday()][DAYPARTS.index(part)] += 1
    timed = sum(parts.values())
    key, label, line = rhythm_words(parts, timed)
    busiest = max(range(7), key=lambda d: (weekdays[d], -d))
    return {
        "hours": hours, "weekdays": weekdays, "grid": grid, "timed": timed,
        "dayparts": {p: parts[p] for p in DAYPARTS},
        "key": key, "label": label, "line": line,
        "busiest_weekday": WEEKDAYS[busiest] if weekdays[busiest] else None,
    }


def rhythm_words(parts: Counter, timed: int) -> tuple[str | None, str | None, str | None]:
    """(key, label, line) for when someone goes out, or Nones with nothing timed."""
    if not timed:
        return None, None, None
    share = {p: parts[p] / timed for p in DAYPARTS}
    if share["evening"] >= 0.5:
        return "evening", "Evening person", "Most of your events started after 5 PM."
    if share["morning"] >= 0.4:
        return "morning", "Morning person", "A lot of your events started before noon."
    if share["afternoon"] >= 0.5:
        return "afternoon", "Afternoon regular", "Afternoons were your time."
    return "anytime", "Around the clock", "Morning, afternoon or evening: you went whenever."


def longest_run(ordered: list[date], step: timedelta) -> int:
    """The longest run of dates exactly `step` apart in a sorted list."""
    best = run = 0
    previous = None
    for day in ordered:
        run = run + 1 if previous is not None and day - previous == step else 1
        best = max(best, run)
        previous = day
    return best


def calendar(rows: list[dict]) -> dict:
    """The days they went out (local dates with counts), how many, the longest runs of
    days and of weeks (Monday to Sunday) with an event, and the busiest week."""
    days = Counter(local_start(r).date() for r in rows)
    weeks = Counter(d - timedelta(days=d.weekday()) for d in days.elements())
    busiest = min(weeks.items(), key=lambda kv: (-kv[1], kv[0])) if weeks else None
    return {
        "days": [{"date": d.isoformat(), "count": n} for d, n in sorted(days.items())],
        "active_days": len(days),
        "day_streak": longest_run(sorted(days), timedelta(days=1)),
        "week_streak": longest_run(sorted(weeks), timedelta(weeks=1)),
        "busiest_week": {"start": busiest[0].isoformat(), "count": busiest[1]} if busiest else None,
    }


# -- the bird and the badges -----------------------------------------------------------------

# "What bird are you this month?": one per category the user leans toward, the flock for
# someone who mostly goes with friends, the Yardbird for an all-rounder, and two for the
# beginning (no events yet, or fewer than HATCH_EVENTS).
BIRDS = {
    "egg": ("🥚", "Still in the nest", "Go to one event and your bird hatches."),
    "hatchling": ("🐣", "The Hatchling", "Just getting your wings."),
    "career": ("🦅", "The Eagle", "Eyes on the horizon: fairs, talks and people who open doors."),
    "academic": ("🦉", "The Owl", "Here for the big ideas: lectures, seminars and late questions."),
    "arts": ("🦚", "The Peacock", "Drawn to color, stage and screen."),
    "social": ("🦜", "The Parrot", "Never misses a good gathering."),
    "community": ("🕊️", "The Dove", "Shows up for the community."),
    "wellness": ("🦩", "The Flamingo", "Balance is everything."),
    "flock": ("🪿", "The Goose", "Flies in formation: friends make every event better."),
    "yardbird": ("🐦", "The Yardbird", "A little of everything, and no single favorite."),
}
# How the "why" line names each category's events.
CATEGORY_WORDS = {
    "career": "career events", "academic": "academic talks and seminars", "arts": "arts and culture",
    "social": "social events", "community": "community and civic events", "wellness": "wellness and recreation",
}
# A category bird needs this share of the events; the flock this share with friends (and
# FLOCK_MIN of them). The stronger of the two, relative to its bar, wins.
CATEGORY_SHARE = 0.4
FLOCK_SHARE = 0.5
FLOCK_MIN = 3


def plural(n: int | float, one: str, many: str | None = None) -> str:
    return f"{n:g} {one if n == 1 else (many or one + 's')}"


def persona(n: int, categories: list[dict], with_friends: int, period: Period, complete: bool = True) -> dict:
    """The bird for this period, with the line that says why. `complete` is False while the
    period is still running, which an empty one says ("No events yet in December.")."""
    def bird(key: str, why: str) -> dict:
        emoji, name, line = BIRDS[key]
        return {"key": key, "emoji": emoji, "name": name, "line": line, "why": why}

    if n == 0:
        return bird("egg", f"No events {'in' if complete else 'yet in'} {period.name}.")
    if n < HATCH_EVENTS:
        left = HATCH_EVENTS - n
        return bird("hatchling", f"{plural(n, 'event')} in {period.name}. {left} more and your bird takes shape.")
    top = next((c for c in categories if c["slug"] in CATEGORY_WORDS), None)
    category_strength = top["count"] / n / CATEGORY_SHARE if top else 0
    flock_strength = with_friends / n / FLOCK_SHARE if with_friends >= FLOCK_MIN else 0
    if flock_strength >= 1 and flock_strength > category_strength:
        return bird("flock", f"{with_friends} of your {n} events were with friends.")
    if category_strength >= 1:
        return bird(top["slug"], f"{top['count']} of your {n} events were {CATEGORY_WORDS[top['slug']]}.")
    if len(categories) == 1:
        return bird("yardbird", f"{n} events, and not one of them fits in a box.")
    return bird("yardbird", f"{len(categories)} kinds of events, and none more than "
                            f"{round(100 * categories[0]['count'] / n)}% of them.")


# Badges: (key, emoji, name, what earns it, goal in a month, goal in a year, the stat it
# counts, the unit a hint counts in). A badge not yet earned says how far it is ("2 more
# evening events"), which is what makes the current month worth checking on.
BADGES = (
    ("first-flight", "🪶", "First flight", "Go to an event", 1, 1, "went", ("event", "events")),
    ("regular", "📅", "Regular", "Go to {goal} events", 4, 24, "went", ("event", "events")),
    ("night-owl", "🌙", "Night owl", "Go to {goal} events that start after 5 PM", 3, 12, "evening",
     ("evening event", "evening events")),
    ("early-bird", "🌅", "Early bird", "Go to {goal} events that start before 11 AM", 2, 8, "early",
     ("morning event", "morning events")),
    ("explorer", "🧭", "Explorer", "Go to events from {goal} different schools", 4, 6, "schools",
     ("school", "schools")),
    ("well-rounded", "🎨", "Well-rounded", "Go to {goal} kinds of events", 4, 5, "categories",
     ("kind of event", "kinds of events")),
    ("free-food", "🍕", "Free food finder", "Go to {goal} events with food", 3, 10, "food",
     ("event with food", "events with food")),
    ("flock", "🪿", "Flock together", "Go to {goal} events a friend is going to", 2, 8, "with_friends",
     ("event with friends", "events with friends")),
    ("on-a-roll", "🔥", "On a roll", "Go out {goal} weeks in a row", 3, 8, "week_streak",
     ("week in a row", "weeks in a row")),
    ("both-banks", "🌉", "Both banks", "Go to events in Cambridge and in Allston", 2, 2, "banks",
     ("bank of the Charles", "banks of the Charles")),
    ("trailblazer", "✨", "Trailblazer", "Go to a kind of event you've never been to", 1, 3, "first_time",
     ("new kind of event", "new kinds of events")),
    ("marathon", "⏱️", "Marathon", "Spend {goal} hours at events", 15, 60, "hours", ("hour", "hours")),
)


def badges(stats: dict, period: Period) -> list[dict]:
    """Every badge with how far along it is: earned first (in BADGES order), then the
    closest to earning."""
    out = []
    for key, emoji, name, description, month_goal, year_goal, stat, (one, many) in BADGES:
        goal = month_goal if period.kind == "month" else year_goal
        value = stats[stat]
        progress = min(value, goal)
        earned = value >= goal
        left = goal - progress
        if earned:
            hint = None
        elif key == "both-banks":
            hint = "One event across the river" if progress else "Events on both sides of the river"
        else:
            left = round(left, 1)
            hint = f"{left:g} more {one if left == 1 else many}"
        out.append({"key": key, "emoji": emoji, "name": name, "description": description.format(goal=goal),
                    "goal": goal, "progress": round(progress, 1), "earned": earned, "hint": hint})
    order = {b["key"]: i for i, b in enumerate(out)}
    return sorted(out, key=lambda b: (not b["earned"], -(b["progress"] / b["goal"]), order[b["key"]]))


# -- queries ---------------------------------------------------------------------------------

# Every user's Going count for events that started in the period (for the percentile).
WENT_BY_USER_SQL = """
SELECT r.user_id, count(*) AS went
FROM rsvps r
JOIN events_effective e ON e.id = r.event_id
WHERE r.status = 'going' AND NOT e.hidden
  AND e.start_time >= %(start)s AND e.start_time < %(end)s AND e.start_time <= %(now)s
GROUP BY r.user_id
"""
# Who counts as a student for the percentile: anyone who had saved, hearted or turned down
# an event by the period's end, and anyone who went to one in it.
POPULATION_SQL = """
SELECT count(*) AS n FROM users u
WHERE u.id = ANY(%(went)s)
   OR EXISTS (SELECT 1 FROM rsvps r WHERE r.user_id = u.id AND r.created_at < %(end)s)
   OR EXISTS (SELECT 1 FROM interactions i WHERE i.user_id = u.id AND i.created_at < %(end)s)
"""
# Decisions made in the period: events hearted (every save sends a heart too), events
# turned down (the latest word on them is still Not for me), and every event that crossed
# their screen: any signal in the raw log (a look on any surface, even the lists' looks the
# ranking does not count as evidence), or any decision.
DECISIONS_SQL = """
SELECT
  (SELECT count(DISTINCT event_id) FROM interactions
     WHERE user_id = %(user_id)s AND action = 'like'
       AND created_at >= %(start)s AND created_at < %(end)s) AS hearts,
  (SELECT count(*) FROM (
       SELECT DISTINCT ON (event_id) action, created_at FROM interactions
       WHERE user_id = %(user_id)s
       ORDER BY event_id, created_at DESC, id DESC) latest
     WHERE latest.action = 'dislike' AND latest.created_at >= %(start)s AND latest.created_at < %(end)s) AS turned_down,
  (SELECT count(*) FROM (
       SELECT event_id FROM event_signals
         WHERE user_id = %(user_id)s AND created_at >= %(start)s AND created_at < %(end)s
       UNION
       SELECT event_id FROM interactions
         WHERE user_id = %(user_id)s AND created_at >= %(start)s AND created_at < %(end)s
       UNION
       SELECT event_id FROM rsvps
         WHERE user_id = %(user_id)s AND created_at >= %(start)s AND created_at < %(end)s) seen) AS seen
"""
# Events in the period they had their eye on but did not say I'll go to: a Maybe, or a
# heart that still stands.
EYED_SQL = """
SELECT count(*) AS n FROM events_effective e
WHERE NOT e.hidden AND e.start_time >= %(start)s AND e.start_time < %(end)s AND e.start_time <= %(now)s
  AND NOT EXISTS (SELECT 1 FROM rsvps r WHERE r.user_id = %(user_id)s AND r.event_id = e.id AND r.status = 'going')
  AND (EXISTS (SELECT 1 FROM rsvps r WHERE r.user_id = %(user_id)s AND r.event_id = e.id AND r.status = 'interested')
       OR (SELECT i.action FROM interactions i WHERE i.user_id = %(user_id)s AND i.event_id = e.id
           ORDER BY i.created_at DESC, i.id DESC LIMIT 1) = 'like')
"""
# Going RSVPs on events later in the period (the current month's "still to come").
PLANNED_SQL = """
SELECT count(*) AS n FROM rsvps r
JOIN events_effective e ON e.id = r.event_id
WHERE r.user_id = %(user_id)s AND r.status = 'going' AND NOT e.hidden
  AND e.start_time > %(now)s AND e.start_time < %(end)s
"""
# Every category of every event they went to before the period, for "first time".
CATEGORIES_BEFORE_SQL = """
SELECT DISTINCT t.tag_slug
FROM rsvps r
JOIN events_effective e ON e.id = r.event_id
JOIN event_effective_tags t ON t.event_id = e.id AND t.kind = 'category'
WHERE r.user_id = %(user_id)s AND r.status = 'going' AND NOT e.hidden AND e.start_time < %(start)s
"""
WENT_BEFORE_SQL = """
SELECT EXISTS (
  SELECT 1 FROM rsvps r JOIN events_effective e ON e.id = r.event_id
  WHERE r.user_id = %(user_id)s AND r.status = 'going' AND NOT e.hidden AND e.start_time < %(start)s
) AS any
"""
# Going counts per local month, for the period picker.
MONTHS_SQL = """
SELECT to_char(date_trunc('month', e.start_time AT TIME ZONE %(tz)s), 'YYYY-MM') AS month, count(*) AS went
FROM rsvps r
JOIN events_effective e ON e.id = r.event_id
WHERE r.user_id = %(user_id)s AND r.status = 'going' AND NOT e.hidden AND e.start_time <= %(now)s
GROUP BY 1
"""
KEYWORD_LABELS_SQL = """
SELECT slug, label FROM keywords
WHERE slug = ANY(%(slugs)s) AND NOT banned AND merged_into IS NULL
"""


def label_of(index: dict, slug: str | None) -> str:
    row = index.get(slug or "")
    return row["label"] if row else (slug or "other").replace("-", " ").capitalize()


def rank(conn, user_id: int, period: Period, now: datetime) -> dict | None:
    """"Busier than N% of students": the share of everyone who had used the app by the
    period's end (or went to an event in it) who went to fewer events in it. None when the user went to none, or with
    fewer than RANK_MIN_POPULATION people to compare with."""
    params = {"start": period.start, "end": period.end, "now": now}
    counts = {r["user_id"]: r["went"] for r in conn.execute(WENT_BY_USER_SQL, params)}
    mine = counts.get(user_id, 0)
    if not mine:
        return None
    population = conn.execute(POPULATION_SQL, {"end": min(period.end, now), "went": list(counts)}).fetchone()["n"]
    if population < RANK_MIN_POPULATION:
        return None
    at_least = sum(1 for n in counts.values() if n >= mine)
    fewer = max(0, population - at_least)
    return {"percentile": round(100 * fewer / population), "population": population}


def topics(conn, user_id: int, rows: list[dict], period: Period, index: dict) -> tuple[list, list, list]:
    """(categories, subcategories, keywords) of the events they went to. A category is
    `first_time` when they had been to events before the period and none of them had it."""
    n = len(rows)
    primaries = Counter(ranking.primary_category(r) or "other" for r in rows)
    went_before = conn.execute(WENT_BEFORE_SQL, {"user_id": user_id, "start": period.start}).fetchone()["any"]
    before = {r["tag_slug"] for r in conn.execute(CATEGORIES_BEFORE_SQL, {"user_id": user_id, "start": period.start})}
    order = lambda slug: index[slug]["sort_order"] if slug in index else 999  # noqa: E731
    categories = [
        {"slug": slug, "label": label_of(index, slug), "count": count, "share": round(count / n, 3),
         "first_time": bool(went_before) and slug not in before}
        for slug, count in sorted(primaries.items(), key=lambda kv: (-kv[1], order(kv[0])))
    ]
    subs = Counter(t["slug"] for r in rows for t in (r.get("tags_json") or []) if t.get("kind") == "subcategory")
    subcategories = [{"slug": slug, "label": label_of(index, slug), "count": count}
                     for slug, count in sorted(subs.items(), key=lambda kv: (-kv[1], order(kv[0])))][:TOP_SUBCATEGORIES]
    words = Counter(k for r in rows for k in set(r.get("keywords_json") or []))
    top = [slug for slug, _ in words.most_common(TOP_KEYWORDS * 2)]
    labels = {r["slug"]: r["label"] for r in conn.execute(KEYWORD_LABELS_SQL, {"slugs": top})} if top else {}
    cased = ranking.keyword_case(conn, labels) if labels else {}
    keywords = [{"slug": slug, "label": cased.get(slug, labels[slug]), "count": words[slug]}
                for slug in top if slug in labels][:TOP_KEYWORDS]
    return categories, subcategories, keywords


def recap_event(row: dict, index: dict) -> dict:
    """An event they went to, as the page draws it (RecapEvent in contracts/openapi.yaml)."""
    point = point_of(row)
    category = ranking.primary_category(row) or "other"
    return {
        "id": row["id"],
        "title": row["title"],
        "start_time": row["start_time"].isoformat(),
        "end_time": row["end_time"].isoformat() if row.get("end_time") else None,
        "timed": is_timed(row),
        "location_name": row.get("location_name"),
        "location_lat": point[0] if point else None,
        "location_lng": point[1] if point else None,
        "bank": bank(point) if point else None,
        "category": category,
        "category_label": label_of(index, category),
        "source_id": row["source_id"],
        "source_label": ranking.source_label(row["source_id"]),
        "source_url": row.get("source_url"),
        "image_url": row.get("image_url"),
        "friends": [f["username"] for f in (row.get("friends_going_json") or [])],
    }


def next_up(conn, user_id: int, went: int, now: datetime) -> dict:
    """What comes next: their Going plans over the coming month, a goal of one more event
    than this period, and three picks from the coming three weeks, best first by the same
    score the feed sorts by (undecided, timed events only; never a held card)."""
    upcoming = [r for r in db.feed_rows(conn, user_id) if r["start_time"] > now]
    planned = sum(1 for r in upcoming
                  if r["rsvp_status"] == "going" and r["start_time"] <= now + timedelta(days=NEXT_PLAN_DAYS))
    open_rows = [r for r in upcoming
                 if r["start_time"] <= now + timedelta(days=NEXT_PICK_DAYS)
                 and r["rsvp_status"] == "none" and not r["liked"] and is_timed(r)]
    scored = ranking.score_rows(conn, user_id, open_rows, now) if open_rows else []
    picks = [r for r in scored if not r.get("held")][:NEXT_PICKS]
    return {"planned": planned, "goal": went + 1, "picks": picks}


def periods(conn, user: dict, now: datetime) -> list[dict]:
    """The months and years the picker offers, newest first: every month from the one they
    joined (or went to their first event, if earlier) to this one, then the years."""
    counts = {r["month"]: r["went"] for r in conn.execute(
        MONTHS_SQL, {"user_id": user["id"], "now": now, "tz": LOCAL_TZ.key})}
    local = now.astimezone(LOCAL_TZ)
    joined = user["created_at"].astimezone(LOCAL_TZ) if user.get("created_at") else local
    first = min([f"{joined.year:04d}-{joined.month:02d}", *counts])
    y, m = local.year, local.month
    months: list[Period] = []
    while len(months) < PERIOD_MONTHS:
        months.append(month(y, m))
        if months[-1].key <= first:
            break
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    out = [{"key": p.key, "kind": p.kind, "label": p.label, "complete": p.end <= now, "went": counts.get(p.key, 0)}
           for p in months]
    for y in sorted({p.start.year for p in months}, reverse=True):
        p = year(y)
        out.append({"key": p.key, "kind": p.kind, "label": p.label, "complete": p.end <= now,
                    "went": sum(n for key, n in counts.items() if key.startswith(f"{y:04d}-"))})
    return out


def build(conn, user: dict, period: Period, now: datetime) -> dict:
    """The recap (Recap in contracts/openapi.yaml), except `next.picks`, which are feed rows
    for main.py to turn into EventCards."""
    user_id = user["id"]
    index = db.tag_index(conn)
    rows = db.went_rows(conn, user_id, period.start, period.end, now)
    n = len(rows)
    previous = period.previous()
    previous_went = len(db.went_rows(conn, user_id, previous.start, previous.end, now))
    params = {"user_id": user_id, "start": period.start, "end": period.end, "now": now}
    decisions = conn.execute(DECISIONS_SQL, params).fetchone()
    eyed = conn.execute(EYED_SQL, params).fetchone()["n"]
    planned = conn.execute(PLANNED_SQL, params).fetchone()["n"]

    categories, subcategories, keywords = topics(conn, user_id, rows, period, index) if rows else ([], [], [])
    sources = Counter(r["source_id"] for r in rows)
    schools = sum(1 for s in sources if s not in db.AGGREGATOR_SOURCES)
    spots = places(rows)
    banks = sorted({bank(p) for p in map(point_of, rows) if p is not None} - {None})
    farthest = max((r for r in rows if point_of(r)), key=lambda r: km_between(point_of(r), HARVARD_YARD), default=None)
    farthest_km = km_between(point_of(farthest), HARVARD_YARD) if farthest else 0
    friends = Counter(f["username"] for r in rows for f in (r.get("friends_going_json") or []))
    with_friends = sum(1 for r in rows if r.get("friends_going_json"))
    timed = [local_start(r) for r in rows if is_timed(r)]
    when = rhythm(rows)
    days = calendar(rows)
    hours = sum(hours_at(r) for r in rows)
    stats = {
        "went": n, "evening": sum(1 for t in timed if t.hour >= EVENING_HOUR),
        "early": sum(1 for t in timed if t.hour < EARLY_HOUR), "schools": schools,
        "categories": len(categories), "food": sum(1 for r in rows if "food-provided" in general_tags(r)),
        "with_friends": with_friends, "week_streak": days["week_streak"], "banks": len(banks),
        "first_time": sum(1 for c in categories if c["first_time"]), "hours": hours,
    }
    return {
        "period": period.as_json(now),
        "previous": {"key": previous.key, "label": previous.label, "name": previous.name, "went": previous_went},
        "periods": periods(conn, user, now),
        "totals": {
            "went": n, "planned": planned, "hours": round(hours * 2) / 2, "places": len(spots),
            "schools": schools, "categories": len(categories), "km": round(path_km(rows), 1),
            "eyed": eyed, "hearts": decisions["hearts"], "turned_down": decisions["turned_down"],
            "seen": decisions["seen"], "with_friends": with_friends, "food": stats["food"],
            "evening": stats["evening"],
        },
        "rank": rank(conn, user_id, period, now),
        "events": [recap_event(r, index) for r in rows],
        "places": spots[:TOP_PLACES],
        "home_base": spots[0] if spots and spots[0]["count"] >= 2 else None,
        "farthest": ({"title": farthest["title"], "location_name": farthest.get("location_name"),
                      "km": round(farthest_km, 1)} if farthest and farthest_km >= 0.5 else None),
        "banks": banks,
        "categories": categories,
        "subcategories": subcategories,
        "keywords": keywords,
        "sources": [{"source_id": s, "label": ranking.source_label(s), "count": c,
                     "aggregator": s in db.AGGREGATOR_SOURCES} for s, c in sources.most_common()],
        "rhythm": when,
        "calendar": days,
        "friends": [{"username": u, "count": c} for u, c in friends.most_common(TOP_FRIENDS)],
        "persona": persona(n, categories, with_friends, period, complete=period.end <= now),
        "badges": badges(stats, period),
        "next": next_up(conn, user_id, n, now),
    }
