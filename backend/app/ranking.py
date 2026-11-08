"""Pecking Order in the backend: the stored totals, the writes that move them, the ranked feed.

The math lives in recommender/pecking.py and knows nothing about Postgres. This module
is everything around it that does:

    current_outcome   what a user's rows say about one event (the RSVP if there is one,
                      else the latest interaction): the input to every update
    record_change     after a write to interactions or rsvps, move the user's totals
                      from the outcome before the write to the one after
    ranked            the feed rows in Pecking Order: score descending, soonest among
                      equals, which is plain soonest-first for a user with no history
    rebuild / check   the totals recomputed from the history tables, and the proof that
                      the incremental ones agree with them
    profile_changed   after PUT /me/profile: that user's totals rebuilt, so the new
                      profile's picks count and the old one's no longer do

    python -m app.ranking --check [--user N]     compare stored totals with a rebuild; exit 1 on a mismatch
    python -m app.ranking --rebuild [--user N]   recompute the totals from the history and store them
    python -m app.ranking --show --user N        one user's tag tastes, strongest first
    python -m app.ranking --offline              the nightly pass: refit the engagement
                                                 weights, rebuild every user's totals,
                                                 recompute the population tastes

Vocabulary: one flat bag per event, the classifier's keywords (event_keywords) plus
the taxonomy slugs (event_effective_tags). The taxonomy slugs were originally kept out
(2026-10-29); they were poured in with the engagement work because keywords are empty
while llm-service is in stub mode, and the rule tags are all an event has then — see
docs/decisions/0006-engagement-signals.md. Implicit engagement enters the same totals
as pseudo-outcomes (app/signals.py), and so does the onboarding questionnaire
(users.profile: one pseudo-outcome whose bag is every pick, PROFILE_* below);
rebuild and check cover all three.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from recommender import engagement, pecking

from . import db

log = logging.getLogger(__name__)

# One row per (user, event) pair: the current RSVP and the latest interaction, which
# pecking.resolve turns into the pair's one outcome.
_PAIR_COLUMNS = """
    p.user_id, p.event_id,
    r.status AS rsvp_status, r.updated_at AS rsvp_at,
    li.action AS interaction, li.created_at AS interaction_at
"""
_PAIR_JOINS = """
LEFT JOIN rsvps r ON r.user_id = p.user_id AND r.event_id = p.event_id
LEFT JOIN LATERAL (
    SELECT i.action, i.created_at FROM interactions i
    WHERE i.user_id = p.user_id AND i.event_id = p.event_id
    ORDER BY i.created_at DESC, i.id DESC
    LIMIT 1
) li ON true
"""
OUTCOME_SQL = f"""
SELECT {_PAIR_COLUMNS}
FROM (SELECT %(user_id)s::int AS user_id, %(event_id)s::int AS event_id) p
{_PAIR_JOINS}
"""
HISTORY_SQL = f"""
SELECT {_PAIR_COLUMNS}
FROM (SELECT user_id, event_id FROM rsvps UNION SELECT user_id, event_id FROM interactions) p
{_PAIR_JOINS}
WHERE %(user_id)s::int IS NULL OR p.user_id = %(user_id)s
ORDER BY p.user_id, p.event_id
"""
# The flat bag: keywords, taxonomy slugs and the event's source together (see the
# module docstring). The source enters as `source:<source_id>`, so a user who keeps
# saving one school's events and passing on the rest has a taste for that source
# itself, not only for the topics it happens to carry (the MVP in CLAUDE.md:
# weight events by which sources the user likes).
SOURCE_PREFIX = "source:"
BAG_SQL = """
SELECT keyword_slug AS slug FROM event_keywords WHERE event_id = %(event_id)s
UNION
SELECT tag_slug FROM event_effective_tags WHERE event_id = %(event_id)s
UNION
SELECT 'source:' || source_id FROM events WHERE id = %(event_id)s
ORDER BY slug
"""
BAGS_SQL = """
SELECT event_id, keyword_slug AS slug FROM event_keywords WHERE event_id = ANY(%(ids)s)
UNION
SELECT event_id, tag_slug FROM event_effective_tags WHERE event_id = ANY(%(ids)s)
UNION
SELECT id, 'source:' || source_id FROM events WHERE id = ANY(%(ids)s)
"""


def _resolve(row: dict) -> tuple[str, datetime] | None:
    return pecking.resolve(row["rsvp_status"], row["rsvp_at"], row["interaction"], row["interaction_at"])


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def current_outcome(conn, user_id: int, event_id: int) -> tuple[str, datetime] | None:
    """(outcome, when) for this pair from the rows as they stand, or None for no signal."""
    return _resolve(conn.execute(OUTCOME_SQL, {"user_id": user_id, "event_id": event_id}).fetchone())


def event_bag(conn, event_id: int) -> list[str]:
    """The event's flat bag: keywords plus taxonomy slugs, what Pecking Order scores on."""
    return [r["slug"] for r in conn.execute(BAG_SQL, {"event_id": event_id})]


def event_bags(conn, event_ids: list[int]) -> dict[int, list[str]]:
    """The same for several events at once, {event_id: [slug, ...]}."""
    bags: dict[int, list[str]] = defaultdict(list)
    if event_ids:
        for r in conn.execute(BAGS_SQL, {"ids": sorted(set(event_ids))}):
            bags[r["event_id"]].append(r["slug"])
    return bags


def bag_of_row(row: dict) -> list[str]:
    """The same, from a feed row (`keywords_json`, `tags_json`, `source_id`)."""
    keywords = list(row.get("keywords_json") or [])
    slugs = [t["slug"] for t in (row.get("tags_json") or [])]
    source = [SOURCE_PREFIX + row["source_id"]] if row.get("source_id") else []
    return sorted(set(keywords) | set(slugs) | set(source))


# -- what the feed reads besides the totals: similarity, neighbours, the crowd, own saves --

SIMILARITY_SQL = "SELECT tag_a, tag_b, m FROM tag_similarity"

# Every (user, event) with a positive outcome on one of these events: an RSVP (going
# or interested) or a latest interaction that is a like.
POSITIVE_PAIRS_SQL = """
SELECT user_id, event_id FROM rsvps
WHERE status IN ('going', 'interested') AND event_id = ANY(%(ids)s)
UNION
SELECT user_id, event_id FROM (
    SELECT DISTINCT ON (user_id, event_id) user_id, event_id, action FROM interactions
    WHERE event_id = ANY(%(ids)s)
    ORDER BY user_id, event_id, created_at DESC, id DESC
) li WHERE li.action = 'like'
"""
NEIGHBOUR_SUPPORT_SQL = f"""
SELECT p.event_id, sum(n.similarity) AS support, count(*) AS n
FROM ({POSITIVE_PAIRS_SQL}) p
JOIN user_neighbours n ON n.neighbour_id = p.user_id AND n.user_id = %(user_id)s
GROUP BY p.event_id
"""
# The events the discount table is learned from: everything visible from the last
# six months, so a tag's company is judged on recent events, not a stale catalogue.
RECENT_EVENT_IDS_SQL = """
SELECT id FROM events_effective
WHERE NOT hidden AND duplicate_of IS NULL AND start_time >= now() - interval '180 days'
"""
# The engagement fit's rows: every pair with signals, its explicit outcome if any, and
# its aggregates CUT AT THE DECISION (the first RSVP or like/dislike, plus a grace
# window for the look that was in progress when the button was pressed). Lifetime
# aggregates leaked the label: people reopen and re-read what they saved, so the fit
# learned that engagement follows a like instead of predicting it.
FIT_SQL = f"""
WITH pairs AS (SELECT DISTINCT user_id, event_id FROM event_signals),
decided AS (
    SELECT {_PAIR_COLUMNS}, LEAST(r.created_at, fi.first_at) AS decided_at
    FROM pairs p
    {_PAIR_JOINS}
    LEFT JOIN LATERAL (
        SELECT min(i.created_at) AS first_at FROM interactions i
        WHERE i.user_id = p.user_id AND i.event_id = p.event_id AND i.action IN ('like', 'dislike')
    ) fi ON true
)
SELECT d.user_id, d.event_id, d.rsvp_status, d.rsvp_at, d.interaction, d.interaction_at,
       count(*) FILTER (WHERE s.kind = 'impression') AS impressions,
       LEAST(COALESCE(sum(s.ms) FILTER (WHERE s.kind = 'dwell'), 0), %(cap)s) AS dwell_ms,
       count(*) FILTER (WHERE s.kind = 'detail') AS details,
       count(*) FILTER (WHERE s.kind = 'link') AS links,
       count(*) FILTER (WHERE s.kind = 'pass') AS passes,
       COALESCE(sum(s.position) FILTER (WHERE s.kind IN ('impression', 'dwell')), 0) AS rank_sum,
       count(s.position) FILTER (WHERE s.kind IN ('impression', 'dwell')) AS rank_n
FROM decided d
JOIN event_signals s ON s.user_id = d.user_id AND s.event_id = d.event_id
WHERE d.decided_at IS NULL OR s.created_at <= d.decided_at + %(grace)s
GROUP BY d.user_id, d.event_id, d.rsvp_status, d.rsvp_at, d.interaction, d.interaction_at
ORDER BY d.user_id, d.event_id
"""
FIT_GRACE = timedelta(minutes=2)


def similarity(conn) -> dict[str, dict[str, float]]:
    """The tag discount table the offline pass last wrote ({tag: {other: m}}); empty
    until the first pass, which pecking reads as the identity."""
    sim: dict[str, dict[str, float]] = {}
    for r in conn.execute(SIMILARITY_SQL):
        sim.setdefault(r["tag_a"], {})[r["tag_b"]] = r["m"]
    return sim


def neighbour_support(conn, user_id: int, event_ids: list[int]) -> dict[int, tuple[float, int]]:
    """Per event, (the summed similarity of this user's neighbours who saved it, how
    many of them did): the "people with tastes like yours" part of a score."""
    if not event_ids:
        return {}
    rows = conn.execute(NEIGHBOUR_SUPPORT_SQL, {"user_id": user_id, "ids": sorted(set(event_ids))})
    return {r["event_id"]: (float(r["support"]), int(r["n"])) for r in rows}


def recent_bags(conn) -> dict[int, list[str]]:
    """Every recent visible event's bag, what the discount table is learned from."""
    return event_bags(conn, [r["id"] for r in conn.execute(RECENT_EVENT_IDS_SQL)])


# -- the stored totals -----------------------------------------------------------------------

def load_totals(conn, user_id: int, *, lock: bool = False) -> pecking.Totals:
    """The user's totals as stored; empty totals for a user without a row.

    With `lock`, the head row is created if missing and locked until the transaction
    ends, so two writes for one user queue up instead of both reading the same totals
    and the second overwriting the first.
    """
    if lock:
        conn.execute("INSERT INTO user_stats (user_id, as_of) VALUES (%s, now()) ON CONFLICT (user_id) DO NOTHING",
                     (user_id,))
    head = conn.execute("SELECT w, r, q, wi, ri, qi, as_of FROM user_stats WHERE user_id = %s"
                        + (" FOR UPDATE" if lock else ""), (user_id,)).fetchone()
    if head is None:
        return pecking.Totals()
    totals = pecking.Totals(as_of=head["as_of"], W=head["w"], R=head["r"], Q=head["q"],
                            Wi=head["wi"], Ri=head["ri"], Qi=head["qi"])
    for row in conn.execute("SELECT tag_slug, d, r, di, ri, last_at FROM user_tag_stats WHERE user_id = %s",
                            (user_id,)):
        totals.tags[row["tag_slug"]] = pecking.TagTotals(D=row["d"], R=row["r"], Di=row["di"], Ri=row["ri"],
                                                         last_at=row["last_at"])
    return totals


def save_totals(conn, user_id: int, totals: pecking.Totals, *, replace: bool = False) -> None:
    """Write the totals back. `replace` drops the tag rows the totals no longer have (a rebuild)."""
    if totals.as_of is None:
        totals.as_of = _now(None)
    conn.execute(
        """
        INSERT INTO user_stats (user_id, w, r, q, wi, ri, qi, as_of) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id) DO UPDATE SET w = EXCLUDED.w, r = EXCLUDED.r, q = EXCLUDED.q,
            wi = EXCLUDED.wi, ri = EXCLUDED.ri, qi = EXCLUDED.qi, as_of = EXCLUDED.as_of
        """,
        (user_id, totals.W, totals.R, totals.Q, totals.Wi, totals.Ri, totals.Qi, totals.as_of),
    )
    if replace:
        conn.execute("DELETE FROM user_tag_stats WHERE user_id = %s", (user_id,))
    if totals.tags:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO user_tag_stats (user_id, tag_slug, d, r, di, ri, last_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, tag_slug) DO UPDATE SET d = EXCLUDED.d, r = EXCLUDED.r,
                    di = EXCLUDED.di, ri = EXCLUDED.ri, last_at = EXCLUDED.last_at
                """,
                [(user_id, slug, tt.D, tt.R, tt.Di, tt.Ri, tt.last_at) for slug, tt in totals.tags.items()],
            )


def record_change(conn, user_id: int, event_id: int, before: tuple[str, datetime] | None,
                  now: datetime | None = None) -> bool:
    """Move the user's totals after a write to interactions or rsvps for this event.

    Call it inside the same transaction as the write, with `before` taken by
    `current_outcome` before the write. A pair that ends with no signal (an RSVP
    deleted, the heart taken back) has its old contribution retracted. Returns
    whether anything moved.
    """
    from . import signals  # late: signals imports this module

    after = current_outcome(conn, user_id, event_id)
    if after == before:
        return False
    if after is not None:
        # An explicit outcome now owns the pair: its implicit contribution leaves first.
        signals.retract_applied(conn, user_id, event_id, now)
    totals = load_totals(conn, user_id, lock=True)
    bag = event_bag(conn, event_id)
    if after is None:
        pecking.retract(totals, before, _now(now), bag)
    else:
        pecking.update(totals, after[0], after[1], bag, previous=before)
    save_totals(conn, user_id, totals)
    if after is None:
        # The explicit outcome was withdrawn: the engagement evidence speaks again.
        signals.apply_implicit(conn, user_id, event_id, now)
    return True


# -- the ranked feed -------------------------------------------------------------------------

def population(conn) -> dict[str, float]:
    """The crowd's taste per tag, as the offline pass last computed it. The prior a
    user's own evidence shrinks toward; empty until the first offline run."""
    return {r["tag_slug"]: r["taste"] for r in conn.execute("SELECT tag_slug, taste FROM population_tastes")}


def tastes_for(conn, user_id: int, now: datetime | None = None) -> pecking.Tastes:
    """The user's tastes right now, from the stored totals decayed to the moment,
    shrunk toward the population's tastes where their own evidence is thin."""
    totals = load_totals(conn, user_id)
    now = _now(now)
    if totals.as_of is not None and now > totals.as_of:
        pecking.decay(totals, now)
    return pecking.Tastes(totals, population=population(conn))


def _typical_by_category(rows: list[dict], scores: dict[int, float]) -> dict[str, float]:
    """The crowd's mean score over each category's rows: the spread's fallback
    weight for a category slug the crowd table has no entry for. (The best row's
    score would say more about that row's other tags than about the category.)"""
    total: dict[str, float] = {}
    count: dict[str, int] = {}
    for r in rows:
        cat = _category_of_row(r)
        if cat is not None:
            total[cat] = total.get(cat, 0.0) + scores.get(r["id"], 0.0)
            count[cat] = count.get(cat, 0) + 1
    return {cat: total[cat] / count[cat] for cat in total}


def _category_of_row(row: dict) -> str | None:
    """The row's primary category slug, the facet the exploration pass spreads."""
    for tag in row.get("tags_json") or []:
        if tag.get("kind") == "category":
            return tag["slug"]
    return None


# What each reason says, in the user's words; the kinds are EventCard.reason's enum.
# Which reasons a card shows, and in what order, is the score's own breakdown
# (pecking.attribution): every line is a term of the number the feed sorts by, with
# its weight. These are display knobs only: a term must carry this share of the
# card's strongest term to be listed, and the sheet lists at most this many of each sign.
SHOWN_SHARE = 0.1
MAX_PULLING = 4
MAX_HOLDING = 2
# How much of the user's own history (pecking.Tastes.weight: an explicit decision is 1,
# a card seen 0.4, a card passed over 0.7, faded by age) a term must rest on before it
# speaks for the user. Below, it is worded as the first guess it is: a brand-new
# user's first glances move the feed a little, but one look is not "you like", and
# one pass is not "you often pass on".
SURE_LIKE = 0.9    # about one heart, or a few long looks
SURE_OFTEN = 1.8   # about two decisions, or three cards passed over

# What each part of the ranking is, for the line under a reason in the sheet.
PART_DETAIL = {
    "for-you": "From your hearts and saves, and from the cards you lingered on or passed.",
    "for-you-thin": "A first guess from the few cards like this you spent time on. A heart tells the feed more than a look.",
    "popular": "What students here tend to save, standing in while your own history says little.",
    "held-back-own": "From the cards like this that you passed on or turned down.",
    "held-back-thin": "A first guess from the few cards like this you looked at and moved past. Looking counts a little; Not for me counts more.",
    "held-back-crowd": "Students here rarely save these, and your own history does not say otherwise.",
    "soon": "Sooner events rank a little higher; the lift fades over about a week.",
    "people-like-you": "People whose choices look like yours saved it.",
    "explore": "The feed keeps a mix of kinds of events and sources, so it can notice a new interest.",
}


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


# Short names for the reason text, the ones the cards already show (frontend/src/format.js).
SOURCE_NAMES = {
    "harvard_seas": "Harvard SEAS",
    "harvard_hbs": "Harvard Business School",
    "harvard_gazette": "Harvard Gazette",
    "harvard_library": "Harvard Library",
    "harvard_ocs": "Harvard Career Services",
    "harvard_hks": "Harvard Kennedy School",
    "harvard_ilab": "Harvard Innovation Labs",
    "manual": "hand-added",
}


def source_name(source_id: str) -> str:
    return SOURCE_NAMES.get(source_id) or " ".join(w.capitalize() for w in source_id.split("_"))


KEYWORD_LABELS_SQL = "SELECT slug, label FROM keywords WHERE slug = ANY(%(slugs)s)"


def attribute_labels(conn, slugs) -> dict[str, tuple[str, str]]:
    """{slug: (kind, label)} for naming a bag's tags in words: a source, a taxonomy tag
    (category, subcategory or general: "evening", "in person"), a keyword."""
    out: dict[str, tuple[str, str]] = {}
    taxonomy = db.tag_index(conn)
    keyword_slugs = []
    for slug in set(slugs):
        if slug.startswith(SOURCE_PREFIX):
            out[slug] = ("source", source_name(slug[len(SOURCE_PREFIX):]))
        elif slug in taxonomy:
            out[slug] = ("topic", taxonomy[slug]["label"])
        else:
            keyword_slugs.append(slug)
    if keyword_slugs:
        for r in conn.execute(KEYWORD_LABELS_SQL, {"slugs": keyword_slugs}):
            out[r["slug"]] = ("keyword", r["label"])
    return out


# Words a label keeps capitalized inside a sentence.
PROPER_WORDS = {"Harvard", "MIT", "Boston", "Cambridge"}


def _lower_first(label: str) -> str:
    """A taxonomy label inside a sentence: "Community & Civic" -> "community & civic",
    acronyms and proper names kept ("Harvard ID required" stays as it is)."""
    return " ".join(w if (len(w) > 1 and w.isupper()) or w in PROPER_WORDS else w.lower()
                    for w in label.split())


def _attribute(kind: str, label: str) -> str:
    """A tag as the thing a user likes: "Harvard Kennedy School events", "evening events",
    "events about machine learning"."""
    if kind == "source":
        return f"{label} events"
    if kind == "topic":
        return f"{_lower_first(label)} events"
    return f"events about {_lower_first(label)}"


def _starts(start_time: datetime, now: datetime) -> str:
    hours = (start_time - now).total_seconds() / 3600.0
    if hours <= 0:
        return "Happening now"
    if hours < 24:
        return "Starts within a day"
    days = round(hours / 24)
    return "Starts tomorrow" if days <= 1 else f"Starts in {days} days"


def _reason(kind: str, text: str, detail: str | None, tags: list[str] = (), *,
            weight: float | None, count: int | None = None) -> dict:
    return {"kind": kind, "label": text, "summary": text, "detail": detail, "tags": list(tags),
            "count": count, "weight": None if weight is None else round(weight, 4)}


def explain(terms: list[dict], *, labels: dict[str, tuple[str, str]], start_time, now: datetime,
            neighbour_count: int = 0) -> list[dict]:
    """A card's reasons: its score's terms (pecking.attribution), each in words, with its
    weight, the number of score points it adds or takes away. Strongest pull first, then
    what holds the card back. A tag's term reads as the user's own taste or the crowd's,
    whichever share of it is larger, and the user's own in words as sure as the history
    behind it (SURE_LIKE, SURE_OFTEN); the clock and the neighbours are their own terms.
    Nothing here decides what matters: the breakdown does, and these only phrase it."""
    rows = []
    for term in terms:
        value = term["value"]
        if term["part"] == "taste":
            tag = term["tag"]
            what = _attribute(*(labels.get(tag) or ("keyword", tag.replace("-", " "))))
            own_led = abs(term["own"]) >= abs(term["crowd"])
            history = term.get("evidence", 0.0)
            if value > 0 and not own_led:
                kind, text, detail = "popular", f"Popular here: {what}", PART_DETAIL["popular"]
            elif value > 0 and history >= SURE_LIKE:
                kind, text, detail = "for-you", f"You like {what}", PART_DETAIL["for-you"]
            elif value > 0:
                kind, text, detail = "for-you", f"You've shown some interest in {what}", PART_DETAIL["for-you-thin"]
            elif not own_led:
                kind, text, detail = "held-back", f"Rarely saved here: {what}", PART_DETAIL["held-back-crowd"]
            elif history >= SURE_OFTEN:
                kind, text, detail = "held-back", f"You often pass on {what}", PART_DETAIL["held-back-own"]
            else:
                kind, text, detail = "held-back", f"You've passed over {what}", PART_DETAIL["held-back-thin"]
            rows.append(_reason(kind, text, detail, [tag], weight=value))
        elif term["part"] == "time" and start_time is not None:
            rows.append(_reason("soon", _starts(start_time, now), PART_DETAIL["soon"], weight=value))
        elif term["part"] == "neighbours":
            who = _people(neighbour_count) if neighbour_count else "People"
            rows.append(_reason("people-like-you", f"Saved by {who} with tastes like yours",
                                PART_DETAIL["people-like-you"], weight=value, count=neighbour_count or None))
    strongest = max((abs(r["weight"]) for r in rows), default=0.0)
    rows = [r for r in rows if abs(r["weight"]) >= SHOWN_SHARE * strongest]
    pulling = sorted((r for r in rows if r["weight"] > 0), key=lambda r: -r["weight"])[:MAX_PULLING]
    holding = sorted((r for r in rows if r["weight"] < 0), key=lambda r: r["weight"])[:MAX_HOLDING]
    return pulling + holding


def _headline_kind(found: list[dict]) -> str | None:
    """EventCard.reason: what placed the card, the variety pass or its strongest pull."""
    first = found[0] if found else None
    return first["kind"] if first and (first["weight"] is None or first["weight"] > 0) else None


def ranked(conn, user_id: int, rows: list[dict], now: datetime | None = None) -> list[dict]:
    """The feed rows in Pecking Order, each saying why it is where it is.

    The order is pecking.rank's total: the tag score (the user's tastes, shrunk toward
    the crowd's, with the co-occurrence discount), the clock's small bonus for what is
    coming up, and the support of the user's neighbours who saved the event. Then the
    exploration pass on top: a user with no evidence at all gets categories spread by
    the crowd's taste for them (pecking.spread); a user with some, explicit or implicit,
    gets variety over what the cards' scores rest on (pecking.vary) and every fifth
    card near the top given to a category the ranker knows least about or the crowd's
    best pick (pecking.explore_slots). Each row leaves with `reasons` (CardReason,
    strongest first) and `reason` (the first's kind) for the card's "why this?" sheet.
    """
    totals = load_totals(conn, user_id)
    now = _now(now)
    if totals.as_of is not None and now > totals.as_of:
        pecking.decay(totals, now)
    pop = population(conn)
    tastes = pecking.Tastes(totals, population=pop)
    sim = similarity(conn)
    ids = [r["id"] for r in rows]
    support = neighbour_support(conn, user_id, ids)
    events = [{"id": r["id"], "start_time": r["start_time"], "tags": bag_of_row(r), "row": r} for r in rows]
    labels = attribute_labels(conn, {t for e in events for t in e["tags"]})
    scored = [e["row"] for e in pecking.rank(events, tastes, sim, now=now,
                                            support={eid: s for eid, (s, _) in support.items()})]
    # The exploration pass works on the cards the user has not decided on. The deck hides
    # decided ones (hearted or saved), so picks spaced among them would bunch at the top
    # of what the user actually sees: a user with twenty hearts on one school's events
    # saw three other schools' events first. Decided cards go back afterwards, at their
    # score's place, for the pages that list them.
    decided = {r["id"] for r in scored if _is_decided(r)}
    ordered = [r for r in scored if r["id"] not in decided]
    # Each card's score, term by term: the same numbers rank() summed. The reasons are
    # these terms in words, and the variety pass compares cards on what they rest on.
    terms = {e["id"]: pecking.attribution(e["tags"], tastes, start_time=e["start_time"], now=now,
                                          support=support.get(e["id"], (0.0, 0))[0], similarity=sim)
             for e in events}
    totals_by_id = {eid: sum(t["value"] for t in ts) for eid, ts in terms.items()}
    reasons = {
        e["id"]: explain(terms[e["id"]], labels=labels, start_time=e["start_time"], now=now,
                         neighbour_count=support.get(e["id"], (0.0, 0))[1])
        for e in events
    }
    before = {row["id"]: i for i, row in enumerate(ordered)}
    # The crowd's score for every row, once: what the spread and the crowd-pick slot read.
    crowd_scores: dict[int, float] = {}
    if pop:
        crowd_tastes = pecking.Tastes(pecking.Totals(), population=pop)
        crowd_scores = {r["id"]: pecking.score(bag_of_row(r), crowd_tastes, sim) for r in ordered}
    strength = pecking.explore_strength(totals)
    if strength >= 1.0:
        # No evidence at all, explicit or implicit: slots go to categories by the
        # crowd's typical score for the category's events (equal shares when there
        # is no crowd table yet). The spread IS this feed's exploration: every
        # category keeps a floor share, so the newcomer slot below would only
        # duplicate it.
        # Shares follow the crowd's taste for the category itself (its slug's entry in
        # the crowd table, which moves only at the nightly pass, so the mix of a
        # no-history feed is steady between passes); the crowd's mean score over the
        # category's current events is the fallback for a slug the table lacks.
        typical = _typical_by_category(ordered, crowd_scores) if crowd_scores else {}
        weight = (lambda c: pop.get(c, typical.get(c, 0.0))) if (pop or typical) else None  # noqa: E731
        ordered = pecking.spread(ordered, _category_of_row, weight=weight)
    else:
        # Variety over everything the scores rest on (pecking.vary): the longer a run of
        # cards resting on the same tastes (one school, one topic, one keyword), the
        # more a good card resting on something else is worth, so a few hearts on one
        # school's events do not make the feed that school alone. The scores decide
        # what comes in, so what the user keeps turning down is not pulled in.
        ordered = pecking.vary(ordered, lambda row: totals_by_id.get(row["id"], 0.0),
                               lambda row: pecking.drivers(terms.get(row["id"], ())), weight=VARY_WEIGHT)
        # And every fifth card near the top is a newcomer, alternating a category
        # the ranker knows least about with the crowd's best remaining pick.
        crowd = (lambda row: crowd_scores.get(row["id"], 0.0)) if crowd_scores else None  # noqa: E731
        known = lambda category: tastes.familiarity(category, now)  # noqa: E731  evidence, faded by its age
        ordered = pecking.explore_slots(ordered, _category_of_row, crowd=crowd, known=known)
    for i, row in enumerate(ordered):
        found = list(reasons.get(row["id"], []))
        category = _category_of_row(row)
        # A category-carrying card the exploration pass pulled up says so, first, with how
        # far it moved: that is what put it here. One that merely drifted up when others
        # were delayed (no facet, never chosen) does not.
        moved = before[row["id"]] - i
        if moved >= 2 and category is not None:
            found.insert(0, _reason("explore", "Something different for you",
                                    f"Moved up {moved} places to keep your feed varied. {PART_DETAIL['explore']}",
                                    [category], weight=None))
        row["reasons"] = found
        row["reason"] = _headline_kind(found)
    for i, row in enumerate(scored):
        if row["id"] in decided:
            row["reasons"] = list(reasons.get(row["id"], []))
            row["reason"] = _headline_kind(row["reasons"])
            ordered.insert(min(i, len(ordered)), row)
    return ordered


# Score points a card loses per unit of resemblance to the cards just placed (pecking.vary);
# the package's knob, so the feed and the synthetic harness use the same one.
VARY_WEIGHT = pecking.DEFAULT.vary_weight


def _is_decided(row: dict) -> bool:
    """Hearted or saved: what the deck hides (frontend hideDecided). Not for me is
    already out of the feed."""
    return bool(row.get("liked")) or (row.get("rsvp_status") or "none") != "none"

# -- rebuild and check -----------------------------------------------------------------------

# Every pair with implicit signals, with its explicit outcome (if any) joined on, so
# one query says both what the engagement was and whether an explicit action owns it.
# The onboarding questionnaire (users.profile, contracts/profile.schema.json) enters the
# totals as ONE implicit pseudo-outcome whose bag is every pick: the taxonomy slugs as
# they are, the sources as `source:<id>`. One outcome rather than one per pick, so the
# picks shape the user's tag tastes without defining their typical reaction (the
# user-level sums barely move). Dated at the save, so it decays like any other evidence
# and the user's own behaviour takes over as it accumulates; saving the profile again
# refreshes it. The text fields say nothing to the ranking. These two knobs are the whole
# say the profile has: the place to tune.
PROFILE_VALUE = 1.0        # the top of the implicit channel's [-1, 1]: the user said so
PROFILE_CONFIDENCE = 1.0   # counted as a whole outcome, like an explicit decision
PROFILE_SQL = """
SELECT id AS user_id, profile, profile_at FROM users
WHERE profile_at IS NOT NULL AND profile <> '{}'::jsonb
  AND (%(user_id)s::int IS NULL OR id = %(user_id)s)
ORDER BY id
"""


def profile_bag(profile: dict) -> list[str]:
    """A profile's picks as the flat bag the totals speak: taxonomy slugs as they are,
    sources as `source:<id>`. Empty when the profile holds only words."""
    picks = [*profile.get("categories", ()), *profile.get("subcategories", ()), *profile.get("tags", ())]
    picks += [SOURCE_PREFIX + source for source in profile.get("sources", ())]
    return sorted(set(picks))


IMPLICIT_SQL = f"""
SELECT {_PAIR_COLUMNS}, ps.impressions, ps.dwell_ms, ps.details, ps.links, ps.passes,
       ps.rank_sum, ps.rank_n, ps.last_at
FROM (SELECT user_id, event_id FROM pair_signals) p
{_PAIR_JOINS}
JOIN pair_signals ps ON ps.user_id = p.user_id AND ps.event_id = p.event_id
WHERE %(user_id)s::int IS NULL OR p.user_id = %(user_id)s
ORDER BY p.user_id, p.event_id
"""


def value_history(conn, user_id: int | None = None, weights: dict | None = None):
    """Everything the totals are made of, {user_id: [(value, when, confidence, bag)]}:
    the explicit outcomes (latest action per pair, confidence 1), for pairs no
    explicit outcome owns the implicit pseudo-outcome from the pair's aggregates
    under the current engagement weights, and the profile's picks as one more
    pseudo-outcome (PROFILE_SQL). Also returns, for every pair with signals, what
    its applied_* columns should say ({(user, event): (v, conf, at) or None}), so a
    rebuild can leave them in sync."""
    from . import signals  # late: signals imports this module

    weights = weights or signals.load_weights(conn)
    explicit_rows = conn.execute(HISTORY_SQL, {"user_id": user_id}).fetchall()
    implicit_rows = conn.execute(IMPLICIT_SQL, {"user_id": user_id}).fetchall()
    bags = event_bags(conn, [r["event_id"] for r in explicit_rows + implicit_rows])
    out: dict[int, list] = defaultdict(list)
    for r in explicit_rows:
        outcome = _resolve(r)
        if outcome is not None:
            out[r["user_id"]].append(
                (pecking.LADDER[outcome[0]], outcome[1], 1.0, bags.get(r["event_id"], []), "explicit"))
    applied: dict[tuple[int, int], tuple | None] = {}
    for r in implicit_rows:
        pair = (r["user_id"], r["event_id"])
        if _resolve(r) is not None:
            applied[pair] = None
            continue
        value, confidence = engagement.implicit(signals.aggregates_of(r), weights)
        if confidence > 0.0:
            out[r["user_id"]].append((value, r["last_at"], confidence, bags.get(r["event_id"], []), "implicit"))
            applied[pair] = (value, confidence, r["last_at"])
        else:
            applied[pair] = None
    for r in conn.execute(PROFILE_SQL, {"user_id": user_id}).fetchall():
        bag = profile_bag(r["profile"] or {})
        if bag:
            out[r["user_id"]].append((PROFILE_VALUE, r["profile_at"], PROFILE_CONFIDENCE, bag, "implicit"))
    return out, applied


def _users_with_totals(conn, user_id: int | None) -> set[int]:
    sql = "SELECT user_id FROM user_stats" + (" WHERE user_id = %(user_id)s" if user_id is not None else "")
    return {r["user_id"] for r in conn.execute(sql, {"user_id": user_id})}


def rebuild(conn, user_id: int | None = None, now: datetime | None = None) -> dict:
    """Recompute and store the totals from the history tables and the signal
    aggregates, for one user or for everyone, and bring every pair's applied_*
    columns in line. A user who has totals but no outcomes left gets empty ones."""
    now = _now(now)
    rows, applied = value_history(conn, user_id)
    targets = set(rows) | _users_with_totals(conn, user_id) | ({user_id} if user_id is not None else set())
    for uid in sorted(targets):
        save_totals(conn, uid, pecking.rebuild_values(rows.get(uid, []), now), replace=True)
    if applied:
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE pair_signals SET applied_value = %s, applied_confidence = %s, applied_at = %s"
                " WHERE user_id = %s AND event_id = %s",
                [((*entry, uid, eid) if entry else (None, None, None, uid, eid))
                 for (uid, eid), entry in applied.items()])
    log.info("rebuilt totals for %d user(s) from %d outcome(s)", len(targets), sum(map(len, rows.values())))
    return {"users": len(targets), "outcomes": sum(map(len, rows.values())), "as_of": now.isoformat()}


def profile_changed(conn, user_id: int, now: datetime | None = None) -> dict:
    """After PUT /me/profile: the user's totals rebuilt from their history, which now
    holds the new profile and no longer the old one. A rebuild rather than an
    incremental move because the profile is replaced whole and one user's history is
    small. Same transaction as the save, inside the route's savepoint."""
    return rebuild(conn, user_id, now)


def _difference(a: pecking.Totals, b: pecking.Totals) -> float:
    diffs = [abs(a.W - b.W), abs(a.R - b.R), abs(a.Q - b.Q),
             abs(a.Wi - b.Wi), abs(a.Ri - b.Ri), abs(a.Qi - b.Qi)]
    for slug in set(a.tags) | set(b.tags):
        ta, tb = a.tags.get(slug, pecking.TagTotals()), b.tags.get(slug, pecking.TagTotals())
        diffs += [abs(ta.D - tb.D), abs(ta.R - tb.R), abs(ta.Di - tb.Di), abs(ta.Ri - tb.Ri)]
    return max(diffs)


def check(conn, user_id: int | None = None, now: datetime | None = None, tolerance: float = 1e-6) -> dict:
    """Compare the stored totals with a fresh rebuild, user by user, writing nothing.
    The design's own test (DESIGN.md 2.10), run against the real database. Exact
    right after a rebuild; a weight refit in between shows up here until the next
    one, which is why the offline pass refits first and rebuilds second."""
    now = _now(now)
    rows, _ = value_history(conn, user_id)
    targets = set(rows) | _users_with_totals(conn, user_id)
    worst, worst_user = 0.0, None
    for uid in sorted(targets):
        stored = load_totals(conn, uid)
        if stored.as_of is not None and now > stored.as_of:
            pecking.decay(stored, now)
        diff = _difference(stored, pecking.rebuild_values(rows.get(uid, []), now))
        if diff > worst:
            worst, worst_user = diff, uid
    return {"users": len(targets), "max_difference": worst, "worst_user": worst_user, "ok": worst <= tolerance}


def offline(conn, now: datetime | None = None) -> dict:
    """The nightly pass (compose one-shot `ranker`; k8s CronJob 07:55 UTC), the slow
    half of the offline/online split: everything a single click must not wait for.

    1. Refit the engagement weights against the explicit outcomes, if enough pairs
       exist (engagement.fit keeps the hand-set priors otherwise).
    2. Rebuild every user's totals under those weights (also repairs any drift from
       re-tagged events or failed in-transaction updates).
    3. Recompute the population tastes from the rebuilt totals: the prior new and
       thin users are ranked by.
    4. Learn which tags ride the same events (tag_similarity, the discount that
       keeps a synonym pair from scoring twice) and who shares whose tastes
       (user_neighbours, the "people with tastes like yours" part of a score).

    The online half stays in the request path: record_change and record_batch move
    one user's totals in the same transaction as their write.
    """
    from . import signals  # late: signals imports this module

    now = _now(now)
    # The fit's features are each pair's signals up to its decision (FIT_SQL), never
    # the re-reads that follow a save.
    rows = conn.execute(FIT_SQL, {"cap": engagement.DWELL_PAIR_CAP_MS, "grace": FIT_GRACE}).fetchall()
    fit_rows = [(signals.aggregates_of(r), (_resolve(r) or ("", None))[0] in ("going", "interested"))
                for r in rows]
    weights, fit_info = engagement.fit(fit_rows)
    if weights is not None:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO signal_weights (feature, weight, source, n_pairs, auc, updated_at)
                VALUES (%s, %s, 'learned', %s, %s, %s)
                ON CONFLICT (feature) DO UPDATE SET weight = EXCLUDED.weight, source = 'learned',
                    n_pairs = EXCLUDED.n_pairs, auc = EXCLUDED.auc, updated_at = EXCLUDED.updated_at
                """,
                [(k, v, fit_info["n"], fit_info.get("auc"), now) for k, v in weights.items()])

    rebuilt = rebuild(conn, now=now)

    users = sorted(_users_with_totals(conn, None))
    tastes_by_user = {uid: pecking.Tastes(load_totals(conn, uid)) for uid in users}
    pop = pecking.population_tastes(tastes_by_user.values())
    conn.execute("DELETE FROM population_tastes")
    if pop:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO population_tastes (tag_slug, taste, as_of) VALUES (%s, %s, %s)",
                            [(slug, taste, now) for slug, taste in pop.items()])

    # Sources stay out of the similarity table: the discount is for tags that say the
    # same thing (synonyms, a category and its own keywords). A source says who runs
    # an event, not what it is about, and an organizer that specializes would otherwise
    # look like a synonym of its topics and erase them.
    sim = pecking.cooccurrence([t for t in bag if not t.startswith(SOURCE_PREFIX)]
                               for bag in recent_bags(conn).values())
    pairs = [(a, b, m, now) for a, others in sim.items() for b, m in others.items()]
    conn.execute("DELETE FROM tag_similarity")
    if pairs:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO tag_similarity (tag_a, tag_b, m, as_of) VALUES (%s, %s, %s, %s)", pairs)
    links = [(uid, other, s, now) for uid, others in pecking.neighbours(tastes_by_user).items() for other, s in others]
    conn.execute("DELETE FROM user_neighbours")
    if links:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO user_neighbours (user_id, neighbour_id, similarity, as_of)"
                            " VALUES (%s, %s, %s, %s)", links)

    summary = {
        "commit": os.environ.get("GIT_COMMIT", "unknown"),
        "engagement_fit": fit_info,
        "weights": "learned" if weights is not None else "priors",
        "rebuild": rebuilt,
        "population_tags": len(pop),
        "similar_pairs": len(pairs) // 2,
        "neighbour_links": len(links),
        "as_of": now.isoformat(),
    }
    log.info("offline pass: %s", json.dumps(summary, default=str))
    return summary


def show(conn, user_id: int, now: datetime | None = None) -> dict:
    """A user's tastes, strongest first, with the confidence behind each."""
    tastes = tastes_for(conn, user_id, now)
    known = sorted(tastes.known().items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    return {
        "user_id": user_id,
        "mu": round(tastes.mu, 4),
        "sigma": round(tastes.sigma, 4),
        "tastes": [{"keyword": slug, "taste": round(a, 4), "confidence": round(tastes.evidence(slug)[1], 3)}
                   for slug, a in known],
    }


# -- command line ----------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--check", action="store_true", help="compare the stored totals with a rebuild; writes nothing")
    what.add_argument("--rebuild", action="store_true", help="recompute the totals from the history and store them")
    what.add_argument("--show", action="store_true", help="print a user's tastes, strongest first (needs --user)")
    what.add_argument("--offline", action="store_true",
                      help="the nightly pass: refit engagement weights, rebuild, population tastes")
    parser.add_argument("--user", type=int, default=None, help="one user id; every user otherwise")
    args = parser.parse_args(argv)
    if args.show and args.user is None:
        parser.error("--show needs --user")

    logging.basicConfig(level=logging.INFO, format="[ranking] %(message)s")
    with db.connect() as conn:
        if args.show:
            result = show(conn, args.user)
        elif args.rebuild:
            result = rebuild(conn, args.user)
        elif args.offline:
            result = offline(conn)
        else:
            result = check(conn, args.user)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
