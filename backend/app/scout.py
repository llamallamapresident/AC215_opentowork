"""Scout: the LLM recommender (recommender/PLAN.md). One model call reads the user's
profile and the upcoming events, and returns a few of them with a one-sentence reason each.

    POST /me/picks {"count": 5}   ->   {"picks": [{"event": EventCard, "reason": ...}], ...}

The flow, per call:

1. Candidates. Upcoming, visible events the user has not disliked (db.feed_rows) that
   start within SCOUT_WINDOW_DAYS, minus anything they are already going to. Each becomes
   one line: id, when, title, where, kind and tags, source, the start of the description.
   Past SCOUT_MAX_CANDIDATES the list is cut to the Pecking Order top (app/ranking.py),
   so what the model reads is what the feed would show first; the plan's phase B
   (retrieval narrowing through the RAG index) can replace that cut later.
2. Prompt. System: who Scout is and the rules (only listed ids, never invent, one sentence
   per pick written to the user, naming the profile detail it matches). User: today's
   date, the profile as a Markdown block, the candidate lines, the count.
3. Schema. {"picks": [{"event_id", "reason"}]}, no minItems: a model that found three
   good fits must not fail the call.
4. Guards, in code. Ids not among the candidates are dropped, duplicates dropped, the list
   cut to `count`, reasons trimmed. Fewer than `count` is a valid answer.
5. Cache. One set per user per day (scout_picks, migration 0017): the model is called
   once a day per user, or again when the profile changed (its hash is stored) or more
   picks are asked for than were made. "Every new day, five more", and a bill that is
   one call per active user per day.

The profile is the whole input besides the events, so an empty one is refused (422 at the
route): there is nothing to pick from. Stub mode is refused too (503), like /ask: the
stub's placeholder ids never match a candidate, so the answer would always be empty.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import httpx
from psycopg.types.json import Jsonb

from . import db, llm, ranking, tagging

log = logging.getLogger(__name__)

WINDOW_DAYS = int(os.environ.get("SCOUT_WINDOW_DAYS", "30"))
MAX_CANDIDATES = int(os.environ.get("SCOUT_MAX_CANDIDATES", "400"))
DEFAULT_COUNT = 5
MAX_COUNT = 10
DESCRIPTION_CHARS = 160  # of each candidate line
REASON_CHARS = 200       # ScoutPick.reason's maxLength in the spec
# Bumped when the prompt or the candidate line changes, so the day's cache is not
# served across a prompt change (it is part of the profile hash).
PROMPT_VERSION = 1

SYSTEM_PROMPT = (
    "You are Scout, the part of Yardbird that finds a few events for one person at Harvard. "
    "You are given their profile, in their own words and picks, and a numbered list of upcoming "
    "events. Choose the events this person would most want to know about, best first.\n"
    "Rules:\n"
    "- Pick only from the list, by its #id. Never invent an event or an id.\n"
    "- Prefer events that match what they said they are looking for, their interests and picks, "
    "and their availability; pass over what they said to avoid.\n"
    "- Spread the picks across different kinds of events when the profile allows it.\n"
    "- For each pick write ONE sentence to the person (second person, no greeting), naming the "
    "detail of their profile the event matches. Plain, specific, under 200 characters.\n"
    "- Fewer picks than asked is fine when fewer fit well. Return an empty list if nothing fits."
)

USER_PROMPT = """Today is {today} ({timezone}).

## Their profile
{profile}

## Upcoming events, one per line: #id | when | title | where | kind and tags | source | what
{events}

Pick up to {want} events for this person, best first, each with its one-sentence reason."""

PICKS_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "integer", "description": "The #id of an event from the list"},
                    "reason": {"type": "string", "description": "One sentence to the person, under 200 characters"},
                },
                "required": ["event_id", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["picks"],
    "additionalProperties": False,
}

# The profile's fields in the order they are shown to the model, with a label each.
PROFILE_TEXT_FIELDS = (
    ("about", "About them"),
    ("looking_for", "What they want out of events"),
    ("interests", "Interests"),
    ("avoid", "Would rather avoid"),
    ("availability", "When they can go"),
)
PROFILE_PICK_FIELDS = (
    ("categories", "Kinds of events they picked"),
    ("subcategories", "More specifically"),
    ("tags", "Practical preferences"),
    ("sources", "Schools and offices they picked"),
)


class EmptyProfile(ValueError):
    """Nothing in the profile to pick from (the route answers 422)."""


@dataclass
class Picks:
    """What POST /me/picks returns, before the rows become EventCards."""
    picks: list[tuple[dict, str]]  # (event row, reason), best first
    requested: int
    candidates: int
    generated_at: datetime
    cached: bool = False
    usage: dict = field(default_factory=dict)
    model: str | None = None
    gateway_retries: int = 0


# -- the inputs ----------------------------------------------------------------------------

def is_empty_profile(profile: dict | None) -> bool:
    return not any(value for value in (profile or {}).values())


def profile_hash(profile: dict) -> str:
    """The profile and the prompt version, so a changed profile or prompt makes a new set."""
    canonical = json.dumps(profile, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{PROMPT_VERSION}\n{canonical}".encode("utf-8")).hexdigest()[:32]


def profile_text(profile: dict, labels: dict[str, str] | None = None) -> str:
    """The profile as the Markdown block the model reads: the free text first, then the
    picks spelled out as labels (taxonomy labels and source names, never slugs)."""
    labels = labels or {}
    lines = []
    for key, label in PROFILE_TEXT_FIELDS:
        value = profile.get(key)
        if isinstance(value, list):
            value = ", ".join(str(v).strip() for v in value if str(v).strip())
        if value:
            lines.append(f"- {label}: {str(value).strip()}")
    for key, label in PROFILE_PICK_FIELDS:
        slugs = [s for s in profile.get(key) or [] if s]
        if not slugs:
            continue
        if key == "sources":
            names = [ranking.source_name(s) for s in slugs]
        else:
            names = [labels.get(s) or s.replace("-", " ") for s in slugs]
        lines.append(f"- {label}: {', '.join(names)}")
    return "\n".join(lines) if lines else "(nothing written yet)"


_SPACE = re.compile(r"\s+")


def _when(row: dict) -> str:
    start = row["start_time"].astimezone(tagging.LOCAL_TZ)
    text = start.strftime("%a %b %d, %-I:%M %p").replace(" 0", " ")
    end = row.get("end_time")
    if end:
        end = end.astimezone(tagging.LOCAL_TZ)
        if end.date() != start.date():
            text += f" to {end.strftime('%a %b %d').replace(' 0', ' ')}"
    return text


def candidate_line(row: dict, labels: dict[str, str] | None = None) -> str:
    """One event as the model sees it."""
    from .main import tag_fields  # late: main imports this module

    labels = labels or {}
    fields = tag_fields(row)
    kind = fields["category"] or "other"
    tags = [labels.get(s) or s.replace("-", " ") for s in fields["subcategories"] + fields["general_tags"]]
    kind_text = f"{labels.get(kind) or kind}" + (f": {', '.join(tags)}" if tags else "")
    where = row.get("location_name") or ("online" if "virtual" in fields["general_tags"] else "place not listed")
    description = _SPACE.sub(" ", (row.get("description") or "")).strip()[:DESCRIPTION_CHARS]
    title = _SPACE.sub(" ", row["title"]).strip()
    return (f"#{row['id']} | {_when(row)} | {title} | {where} | {kind_text} | "
            f"{ranking.source_name(row['source_id'])} | {description or '(no description)'}")


def candidates(conn, user_id: int, now: datetime, *, window_days: int = WINDOW_DAYS,
               cap: int = MAX_CANDIDATES) -> list[dict]:
    """The events Scout reads: upcoming, visible, not disliked, starting within the window,
    and not already on the user's list as going. Past `cap`, the Pecking Order top."""
    horizon = now + timedelta(days=window_days)
    rows = [r for r in db.feed_rows(conn, user_id)
            if r["start_time"] <= horizon and r.get("rsvp_status") != "going"]
    if len(rows) > cap:
        rows = ranking.ranked(conn, user_id, rows, now)[:cap]
        rows.sort(key=lambda r: (r["start_time"], r["id"]))
    return rows


def build_messages(profile: dict, rows: list[dict], want: int, now: datetime,
                   labels: dict[str, str] | None = None) -> list[dict]:
    today = now.astimezone(tagging.LOCAL_TZ)
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT.format(
            today=today.strftime("%A, %B %d, %Y").replace(" 0", " "),
            timezone=str(tagging.LOCAL_TZ),
            profile=profile_text(profile, labels),
            events="\n".join(candidate_line(r, labels) for r in rows),
            want=want,
        )},
    ]


# -- the guards ---------------------------------------------------------------------------

def choose(parsed: dict, rows: list[dict], want: int) -> list[tuple[dict, str]]:
    """The model's picks, kept only where they name a candidate: unknown ids and
    duplicates dropped, the list cut to `want`, each reason trimmed to one line."""
    by_id = {row["id"]: row for row in rows}
    chosen: list[tuple[dict, str]] = []
    seen: set[int] = set()
    for pick in parsed.get("picks") or []:
        if not isinstance(pick, dict):
            continue
        try:
            event_id = int(pick.get("event_id"))
        except (TypeError, ValueError):
            continue
        if event_id not in by_id or event_id in seen:
            continue
        reason = _SPACE.sub(" ", str(pick.get("reason") or "")).strip()
        if len(reason) > REASON_CHARS:
            reason = reason[:REASON_CHARS - 1].rstrip() + "…"
        seen.add(event_id)
        chosen.append((by_id[event_id], reason))
        if len(chosen) == want:
            break
    return chosen


# -- the cache -----------------------------------------------------------------------------

def today_for(now: datetime) -> date:
    """The day a set of picks is for: the local calendar day, like the prompt's "today"."""
    return now.astimezone(tagging.LOCAL_TZ).date()


def cached(conn, user_id: int, day: date) -> dict | None:
    return conn.execute("SELECT * FROM scout_picks WHERE user_id = %s AND for_day = %s",
                        (user_id, day)).fetchone()


def store(conn, user_id: int, day: date, result: Picks, hash_: str) -> None:
    conn.execute(
        """
        INSERT INTO scout_picks (user_id, for_day, requested, candidates, picks, profile_hash, model, usage, generated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, for_day) DO UPDATE SET
            requested = EXCLUDED.requested, candidates = EXCLUDED.candidates, picks = EXCLUDED.picks,
            profile_hash = EXCLUDED.profile_hash, model = EXCLUDED.model, usage = EXCLUDED.usage,
            generated_at = EXCLUDED.generated_at
        """,
        (user_id, day, result.requested, result.candidates,
         Jsonb([{"event_id": row["id"], "reason": reason} for row, reason in result.picks]),
         hash_, result.model, Jsonb(result.usage), result.generated_at),
    )


_CARDS_SQL = f"""
SELECT e.*, COALESCE(r.status, 'none') AS rsvp_status, {db.CARD_TAGS_COLUMNS}, {db.LIKED}
FROM events_effective e
LEFT JOIN rsvps r ON r.event_id = e.id AND r.user_id = %(user_id)s
{db.CARD_TAGS_JOIN}
{db.CARD_GOING_COUNT_JOIN}
WHERE e.id = ANY(%(ids)s) AND {db.UPCOMING} AND {db.VISIBLE}
"""


def cards_for(conn, user_id: int, ids: list[int]) -> dict[int, dict]:
    """The picked events as the user sees them now. One that has since passed or been
    hidden is simply missing, and the day's set is served without it."""
    if not ids:
        return {}
    rows = conn.execute(_CARDS_SQL, {"user_id": user_id, "ids": ids}).fetchall()
    return {row["id"]: row for row in rows}


def from_cache(conn, user_id: int, row: dict, want: int) -> Picks:
    saved = list(row["picks"] or [])[:want]
    by_id = cards_for(conn, user_id, [p["event_id"] for p in saved])
    picks = [(by_id[p["event_id"]], p["reason"]) for p in saved if p["event_id"] in by_id]
    return Picks(picks, requested=want, candidates=row["candidates"], generated_at=row["generated_at"],
                 cached=True, usage=row["usage"] or {}, model=row["model"])


# -- the call ------------------------------------------------------------------------------

def picks(conn, client: httpx.Client, user_id: int, want: int = DEFAULT_COUNT,
          now: datetime | None = None) -> Picks:
    """Today's picks for the user: from the cache when it holds at least `want` picks made
    from the current profile, else one model call. Raises EmptyProfile with nothing to
    pick from, and llm.LLMError when the model call fails (final: the gateway retried)."""
    now = now or datetime.now(timezone.utc)
    want = max(1, min(int(want), MAX_COUNT))
    profile = db.get_profile(conn, user_id)
    if is_empty_profile(profile):
        raise EmptyProfile("the profile is empty")
    hash_ = profile_hash(profile)
    day = today_for(now)

    row = cached(conn, user_id, day)
    if row is not None and row["profile_hash"] == hash_ and row["requested"] >= want:
        return from_cache(conn, user_id, row, want)

    rows = candidates(conn, user_id, now)
    labels = {slug: tag["label"] for slug, tag in db.tag_index(conn).items()}
    if not rows:
        result = Picks([], requested=want, candidates=0, generated_at=now)
        store(conn, user_id, day, result, hash_)
        return result

    started = time.perf_counter()
    parsed, usage, model, retries = llm.chat_json(
        client, build_messages(profile, rows, want, now, labels), schema_name="ScoutPicks", schema=PICKS_SCHEMA)
    chosen = choose(parsed, rows, want)
    log.info("scout user %s: %d pick(s) of %d from %d candidate(s) in %.0f ms, %s tokens, %s",
             user_id, len(chosen), want, len(rows), (time.perf_counter() - started) * 1000,
             usage.get("total_tokens", "?"), model)
    result = Picks(chosen, requested=want, candidates=len(rows), generated_at=now,
                   usage=usage, model=model, gateway_retries=retries)
    store(conn, user_id, day, result, hash_)
    return result
