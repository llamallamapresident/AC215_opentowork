"""Pecking Order in the backend: the stored totals, the writes that move them, the ranked feed.

The math lives in recommender/pecking.py and knows nothing about Postgres. This module
is everything around it that does:

    current_outcome   what a user's rows say about one event (the RSVP if there is one,
                      else the latest interaction): the input to every update
    record_change     after a write to interactions or rsvps, move the user's totals
                      from the outcome before the write to the one after
    taste_state       a user's tastes right now: the stored totals decayed to the moment,
                      and the same with the profile's picks entered (read time only)
    habits            per tag, what the user decided and passed over, apart from what they
                      merely looked at: what the reasons' words rest on
    score_rows        each row's score, the part of it that is not the clock (match_score)
                      and why, best first: the hook the feed, the assistant and the daily
                      picks share
    ranked            the feed rows in Pecking Order: score_rows' order plus the
                      exploration pass; ranked_page also gives each card its match tier
                      and says whether the user is personalized
    rebuild / check   the totals recomputed from the history tables, and the proof that
                      the incremental ones agree with them
    profile_changed   after PUT /me/profile: that user's totals rebuilt, which also purges
                      the profile pseudo-outcome stored before 2026-11-18

    python -m app.ranking --check [--user N]     compare stored totals with a rebuild; exit 1 on a mismatch
    python -m app.ranking --rebuild [--user N]   recompute the totals from the history and store them
    python -m app.ranking --show --user N        one user's tag tastes, strongest first
    python -m app.ranking --offline              the nightly pass: retrain the engagement
                        [--force-retrain]        model when there is new data and deploy it
                                                 only if it passes the gate, rebuild every
                                                 user's totals, recompute the population tastes
    python -m app.ranking --models               the engagement model registry, newest first
    python -m app.ranking --rollback [--model N] redeploy the previous deployed model (or N,
                                                 or the priors), and rebuild

Vocabulary: one flat bag per event, the classifier's keywords (event_keywords) plus
the taxonomy slugs (event_effective_tags) plus the source. The taxonomy slugs were
originally kept out (2026-10-29); they were poured in with the engagement work because
keywords are empty while llm-service is in stub mode, and the rule tags are all an event
has then — see docs/decisions/0006-engagement-signals.md. Implicit engagement enters the
same totals as pseudo-outcomes (app/signals.py); rebuild and check cover both.

What a user states is not in the totals (decision 0008, 2026-11-18): the profile's picks
(users.profile) are entered into a copy of them every time they are read
(pecking.stated), so a stated preference never decays the way evidence does, is outvoted
as the user's own outcomes pile up, never reaches the crowd's prior, and is never stored
anywhere a rebuild has to reproduce.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import logging
import math
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb
from recommender import engagement, pecking

from . import db, tagging, taxonomy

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
# The same for one user, read through the user's own rows only (the request path:
# Habits on every ranked feed, the written profile's activity count).
USER_HISTORY_SQL = f"""
SELECT {_PAIR_COLUMNS}
FROM (SELECT user_id, event_id FROM rsvps WHERE user_id = %(user_id)s
      UNION SELECT user_id, event_id FROM interactions WHERE user_id = %(user_id)s) p
{_PAIR_JOINS}
ORDER BY p.event_id
"""
# The flat bag: keywords, taxonomy slugs and the event's source together (see the
# module docstring). The source enters as `source:<source_id>`, so a user who keeps
# saving one school's events and passing on the rest has a taste for that source
# itself, not only for the topics it happens to carry (the MVP in CLAUDE.md:
# weight events by which sources the user likes).
#
# Except an aggregator (db.AGGREGATOR_SOURCES: the Harvard Gazette's calendar), which
# repeats every school's events, in every category: its name says where a listing was
# found, not who runs it, so it is not a taste. In the bag it was: a student who passed
# on the Gazette's films read "You often pass on Harvard Gazette events" on an AI talk it
# also listed, and one who liked its films "You like Harvard Gazette events" on an
# Evensong service (review2 P3, 2026-11-18). Its events are scored on what they are.
# Totals stored before then may still hold the tag; load_totals leaves it out, and the
# next rebuild drops it.
SOURCE_PREFIX = "source:"
_NOT_AGGREGATOR = "source_id <> ALL(%(aggregators)s)"
BAG_SQL = f"""
SELECT keyword_slug AS slug FROM event_keywords WHERE event_id = %(event_id)s
UNION
SELECT tag_slug FROM event_effective_tags WHERE event_id = %(event_id)s
UNION
SELECT 'source:' || source_id FROM events WHERE id = %(event_id)s AND {_NOT_AGGREGATOR}
ORDER BY slug
"""
BAGS_SQL = f"""
SELECT event_id, keyword_slug AS slug FROM event_keywords WHERE event_id = ANY(%(ids)s)
UNION
SELECT event_id, tag_slug FROM event_effective_tags WHERE event_id = ANY(%(ids)s)
UNION
SELECT id, 'source:' || source_id FROM events WHERE id = ANY(%(ids)s) AND {_NOT_AGGREGATOR}
"""
AGGREGATOR_TAGS = frozenset(SOURCE_PREFIX + s for s in db.AGGREGATOR_SOURCES)


def in_vocabulary(slug: str) -> bool:
    """Whether a slug can be in a bag at all: everything but an aggregator's source."""
    return slug not in AGGREGATOR_TAGS


def _resolve(row: dict) -> tuple[str, datetime] | None:
    return pecking.resolve(row["rsvp_status"], row["rsvp_at"], row["interaction"], row["interaction_at"])


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def current_outcome(conn, user_id: int, event_id: int) -> tuple[str, datetime] | None:
    """(outcome, when) for this pair from the rows as they stand, or None for no signal."""
    return _resolve(conn.execute(OUTCOME_SQL, {"user_id": user_id, "event_id": event_id}).fetchone())


def decisions_since(conn, user_id: int, since: datetime) -> int:
    """How many events the user has an explicit outcome on (an RSVP, a heart, a Not for
    me) made at or after `since`, each pair counted once, by its current outcome."""
    rows = conn.execute(USER_HISTORY_SQL, {"user_id": user_id}).fetchall()
    return sum(1 for r in rows if (outcome := _resolve(r)) is not None and outcome[1] >= since)


def event_bag(conn, event_id: int) -> list[str]:
    """The event's flat bag: keywords plus taxonomy slugs, what Pecking Order scores on."""
    return [r["slug"] for r in conn.execute(BAG_SQL, {"event_id": event_id,
                                                      "aggregators": sorted(db.AGGREGATOR_SOURCES)})]


def event_bags(conn, event_ids: list[int]) -> dict[int, list[str]]:
    """The same for several events at once, {event_id: [slug, ...]}."""
    bags: dict[int, list[str]] = defaultdict(list)
    if event_ids:
        for r in conn.execute(BAGS_SQL, {"ids": sorted(set(event_ids)), "aggregators": sorted(db.AGGREGATOR_SOURCES)}):
            bags[r["event_id"]].append(r["slug"])
    return bags


def bag_of_row(row: dict) -> list[str]:
    """The same, from a feed row (`keywords_json`, `tags_json`, `source_id`)."""
    keywords = list(row.get("keywords_json") or [])
    slugs = [t["slug"] for t in (row.get("tags_json") or [])]
    source = [SOURCE_PREFIX + row["source_id"]] if row.get("source_id") not in (None, "", *db.AGGREGATOR_SOURCES) else []
    return sorted(set(keywords) | set(slugs) | set(source))


# The taxonomy's general tags (format, access, perks, audience, timing: "free", "evening",
# "in person", "for grad students") count at this share of their taste in a score. They
# say how an event runs, not what it is about, and each rides on much of the catalogue
# (in person on 69% of the dev feed's events, free and afternoon on half, 2026-11-18). At
# full weight they outvoted topics: a student who picked Wellness, weekend and free was
# shown a free weekend AI talk first, and one who had saved four weekend film nights was
# shown weekend lectures among their first cards, because the films' weekend and evening
# tags were learned as strongly as film itself. Halved, the topic decides and a general
# tag tips the balance between topics. Their tastes are untouched (the profile page and
# the reasons still say "You like evening events"); only their share of a score shrinks.
MODIFIER_WEIGHT = 0.5
# The subcategories that name a format, not a subject: a lecture or a seminar can be on
# anything. They count like the general tags. At full weight they outvoted the topics: a
# grad student whose hearts were AI talks that happened to be lectures and seminars was
# offered seven Kennedy School policy talks among her 20 top picks on "You like lecture
# events" alone, because "lecture" rode on every one of her likes while her AI keywords
# were spread thin (review2 P4, 2026-11-18).
FORMAT_SUBCATEGORIES = frozenset({"lecture", "seminar-colloquium", "panel-discussion",
                                  "workshop-training", "conference-symposium"})
FORMAT_WEIGHT = MODIFIER_WEIGHT


def modifier_weights(index: dict) -> dict[str, float]:
    """Every general tag of the taxonomy (db.tag_index) at MODIFIER_WEIGHT, and the format
    subcategories at FORMAT_WEIGHT; topics, sources and keywords count whole (absent)."""
    weights = {slug: MODIFIER_WEIGHT for slug, row in index.items() if row["kind"] == "general"}
    weights.update({slug: FORMAT_WEIGHT for slug in FORMAT_SUBCATEGORIES if slug in index})
    return weights


class Weighted:
    """A user's tastes as a score counts them: each tag's taste times its weight
    (modifier_weights), handed to pecking.score and pecking.attribution in place of the
    Tastes. `evidence` scales the data mean the same way, so attribution's split of a
    term into the user's own part and the crowd's stays exact, and `weight` (how much
    history a tag rests on) is untouched, so reasons word their certainty as before. A
    general tag's weighted taste also meets the noise cut (tau) at its weighted size:
    one that barely registers is left out rather than counted at a half."""
    def __init__(self, tastes: pecking.Tastes, weights: dict[str, float]):
        self.tastes, self.weights = tastes, weights

    def __call__(self, tag: str) -> float:
        return self.tastes(tag) * self.weights.get(tag, 1.0)

    def evidence(self, tag: str) -> tuple[float, float]:
        bar, c = self.tastes.evidence(tag)
        return bar * self.weights.get(tag, 1.0), c

    def weight(self, tag: str) -> float:
        return self.tastes.weight(tag)


def primary_category(row: dict) -> str | None:
    """The category a card shows (main.tag_fields): the admin's primary if they chose
    one, else the rules' or classifier's, else the first category tag in taxonomy order,
    else the extractor's hint for an event never tagged. Also the facet the exploration
    pass spreads, so "something different" is different in the way the card says."""
    categories = [t for t in (row.get("tags_json") or []) if t.get("kind") == "category"]
    primary = (next((t for t in categories if t.get("admin_primary")), None)
               or next((t for t in categories if t.get("auto_primary")), None)
               or (categories[0] if categories else None))
    return primary["slug"] if primary else row.get("category")


# -- what the feed reads besides the totals: similarity, neighbours, the crowd ---------------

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
# Which implicit signals are evidence (app/signals.py is_evidence, where the rule is
# explained): everything but a look (an impression or dwell) on a surface that shows many
# cards at once in an order the user did not pick. Here because the fit below and the
# signals module both read it, and signals imports this module.
LIST_SURFACES = ("catalog", "multiday", "list")
LOOK_KINDS = ("impression", "dwell")
EVIDENCE_SQL = ("NOT (s.surface IN (" + ", ".join(f"'{x}'" for x in LIST_SURFACES) + ")"
                " AND s.kind IN (" + ", ".join(f"'{x}'" for x in LOOK_KINDS) + "))")
# The engagement fit's rows: every pair with signals, its explicit outcome if any, and
# its aggregates CUT AT THE DECISION (the first RSVP or like/dislike, plus a grace
# window for the look that was in progress when the button was pressed). Lifetime
# aggregates leaked the label: people reopen and re-read what they saved, so the fit
# learned that engagement follows a like instead of predicting it. Evidence signals only,
# the same the serving aggregates hold (EVIDENCE_SQL).
FIT_SQL = f"""
WITH pairs AS (SELECT DISTINCT user_id, event_id FROM event_signals s WHERE {EVIDENCE_SQL}),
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
WHERE {EVIDENCE_SQL} AND (d.decided_at IS NULL OR s.created_at <= d.decided_at + %(grace)s)
GROUP BY d.user_id, d.event_id, d.rsvp_status, d.rsvp_at, d.interaction, d.interaction_at
ORDER BY d.user_id, d.event_id
"""
FIT_GRACE = timedelta(minutes=2)

# The crowd's tastes and the tag discount table change only when the offline pass
# rewrites them, yet every feed read both whole (1160 similarity rows in dev). Each is
# kept per process under its table's newest as_of and row count, one cheap query, so a
# pass (or a test writing the table directly) is seen on the very next request.
_CACHE: dict[str, tuple[tuple, object]] = {}


def clear_caches() -> None:
    """Forget the cached crowd tastes, discount table, source labels and keyword case."""
    _CACHE.clear()
    _target_labels.cache_clear()
    _KEYWORD_CASE.clear()


def _cached(conn, table: str, load):
    head = conn.execute(f"SELECT max(as_of) AS as_of, count(*) AS n FROM {table}").fetchone()
    key = (head["as_of"], head["n"])
    hit = _CACHE.get(table)
    if hit is not None and hit[0] == key:
        return hit[1]
    value = load()
    _CACHE[table] = (key, value)
    return value


def similarity(conn) -> dict[str, dict[str, float]]:
    """The tag discount table the offline pass last wrote ({tag: {other: m}}); empty
    until the first pass, which pecking reads as the identity. Read-only for callers:
    the same dict is handed to every request until the table changes."""
    def load():
        sim: dict[str, dict[str, float]] = {}
        for r in conn.execute(SIMILARITY_SQL):
            sim.setdefault(r["tag_a"], {})[r["tag_b"]] = r["m"]
        return sim
    return _cached(conn, "tag_similarity", load)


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
        if not in_vocabulary(row["tag_slug"]):
            continue   # stored before the bag dropped it (an aggregator's source); a rebuild deletes it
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


# -- a user's tastes, the way every read path sees them --------------------------------------

def population(conn) -> dict[str, float]:
    """The crowd's taste per tag, as the offline pass last computed it from what people
    did (never what they stated). The prior a user's own evidence shrinks toward; empty
    until the first offline run. Read-only for callers (cached, see `_cached`)."""
    return _cached(conn, "population_tastes",
                   lambda: {r["tag_slug"]: r["taste"] for r in conn.execute("SELECT tag_slug, taste FROM population_tastes")})


# The profile's pick lists (contracts/profile.schema.json): what the user wants more of,
# and each one's less_ twin, what they want less of.
PROFILE_PICK_FIELDS = ("categories", "subcategories", "tags", "sources")
PROFILE_LESS_FIELDS = tuple(f"less_{field}" for field in PROFILE_PICK_FIELDS)


def profile_bag(profile: dict, *, less: bool = False) -> list[str]:
    """A profile's picks as the flat bag the totals speak: taxonomy slugs as they are,
    sources as `source:<id>`. The "more" lists, or with `less` their less_ twins."""
    prefix = "less_" if less else ""
    picks = [*profile.get(f"{prefix}categories", ()), *profile.get(f"{prefix}subcategories", ()),
             *profile.get(f"{prefix}tags", ())]
    picks += [SOURCE_PREFIX + source for source in profile.get(f"{prefix}sources", ())]
    return sorted(t for t in set(picks) if in_vocabulary(t))


def has_picks(profile: dict) -> bool:
    """Whether a profile states anything the ranking reads: a pick in any list, more or
    less (an aggregator source alone is not one, profile_bag)."""
    return bool(profile_bag(profile) or profile_bag(profile, less=True))


# Below this much evidence (W + Wi, decayed outcomes) the totals hold nothing of the
# user's own: what is left after an outcome is withdrawn is rounding.
EVIDENCE_EPS = 1e-9


@dataclass
class TasteState:
    """One user's tastes at one moment. `revealed` rests on what they did alone (the
    stored totals, decayed to `now`); `tastes` adds what their profile says (its picks
    entered by pecking.stated), and is what the feed ranks by. Keeping both is how a
    reason can tell a pick from a habit: a picked tag's stated share is the difference."""
    now: datetime
    profile: dict
    totals: pecking.Totals          # stored, decayed to `now`
    stated_totals: pecking.Totals   # the same with the picks entered (the same object when there are none)
    population: dict[str, float]
    revealed: pecking.Tastes
    tastes: pecking.Tastes
    picked: frozenset[str] = frozenset()   # the profile's bags, more and less together

    @property
    def personalized(self) -> bool:
        """FeedPage.personalized (contracts/openapi.yaml), which also says whether the cards
        carry match tiers: the profile states something, or the user has made an explicit
        decision (a heart, a save, a Not for me). Looks alone still order the feed
        (pecking.has_evidence counts them, so a lurker gets their own order, variety and
        newcomer slots) but earn no tiers: a tier is a claim in words ("Top pick", "Less
        your thing") stronger than any reason, and the reasons themselves never say "You
        like" on looks; looks are also the weakest evidence the ranking has (0.4 of an
        outcome each, and position-biased: the cards shown first are the ones looked at).
        Until 2026-11-18 (round 1b) any look counted, and a student who had only scrolled
        Catalog saw 39 top picks and 103 good matches."""
        return has_picks(self.profile) or self.totals.W > EVIDENCE_EPS

    def stated_share(self, tag: str) -> float:
        """How much of a picked tag's taste the picks account for: the taste with them
        minus the taste without. 0 for any other tag: entering the picks also moves the
        user's typical reaction a little, and so every other taste, but that is the
        user's own history read against a new baseline, not something they said."""
        return self.tastes(tag) - self.revealed(tag) if tag in self.picked else 0.0


def taste_state(conn, user_id: int, now: datetime | None = None) -> TasteState:
    """The user's tastes right now: the stored totals decayed to the moment and shrunk
    toward the crowd's where their evidence is thin, with and without the profile's
    picks (pecking.stated: each pick one outcome's worth at a fixed place on the centred
    scale, +stated_more spreads for a "more", stated_less for a "less", as of now)."""
    now = _now(now)
    totals = load_totals(conn, user_id)
    if totals.as_of is not None and now > totals.as_of:
        pecking.decay(totals, now)
    profile = db.get_profile(conn, user_id)
    more, less = profile_bag(profile), profile_bag(profile, less=True)
    pop = population(conn)
    revealed = pecking.Tastes(totals, population=pop)
    if not (more or less):
        return TasteState(now, profile, totals, totals, pop, revealed, revealed)
    stated_totals = pecking.stated(totals, now, more, less)
    return TasteState(now, profile, totals, stated_totals, pop, revealed, pecking.Tastes(stated_totals, population=pop),
                      frozenset(more) | frozenset(less))


def tastes_for(conn, user_id: int, now: datetime | None = None) -> pecking.Tastes:
    """The user's tastes right now, as the feed ranks by them: the stored totals decayed
    to the moment, the profile's picks entered, shrunk toward the population's tastes
    where their own evidence is thin."""
    return taste_state(conn, user_id, now).tastes


def personalized(conn, user_id: int) -> bool:
    """Whether the user has told the ranking anything (FeedPage.personalized in
    contracts/openapi.yaml): a pick in their profile, or an explicit decision in their
    stored totals (W > 0; see TasteState.personalized). Two small queries, for the
    routes that do not rank."""
    if has_picks(db.get_profile(conn, user_id)):
        return True
    head = conn.execute("SELECT w AS n FROM user_stats WHERE user_id = %s", (user_id,)).fetchone()
    return head is not None and head["n"] > EVIDENCE_EPS


# -- what the user did, per tag: what the reasons' words rest on ------------------------------

# The pairs a pass decided (the deck's look-and-swipe-away) that no explicit outcome owns:
# the implicit channel holds them (applied_value is set) and they carry a pass.
PASSED_SQL = """
SELECT event_id, COALESCE(applied_at, last_at) AS at FROM pair_signals
WHERE user_id = %(user_id)s AND passes > 0 AND applied_value IS NOT NULL
"""


@dataclass
class Habits:
    """Per tag, decayed to now like the totals: `yes`, the weight of the user's explicit
    positive outcomes (an RSVP, a heart) on events carrying it; `no`, of their Not for
    me's plus the cards they actively passed over (each pass at the totals' pass
    confidence, engagement.IMPLICIT_CONFIDENCE_PASS). A card merely seen, or read, is in
    neither. The totals pool all of it into one taste; the words need to know which it
    was: "You like" is said of hearts and saves, "You often pass on" of Not for me's and
    passes, and looks alone are worded as looks (explain)."""
    yes: dict[str, float]
    no: dict[str, float]


def habits(conn, user_id: int, now: datetime | None = None) -> Habits:
    """The user's Habits as of `now`: their explicit history and their passes, by tag."""
    now = _now(now)
    explicit = [(r["event_id"], _resolve(r)) for r in conn.execute(USER_HISTORY_SQL, {"user_id": user_id})]
    passed = conn.execute(PASSED_SQL, {"user_id": user_id}).fetchall()
    bags = event_bags(conn, [e for e, _ in explicit] + [r["event_id"] for r in passed])
    yes: dict[str, float] = defaultdict(float)
    no: dict[str, float] = defaultdict(float)
    age = lambda at: max(0.0, (now - at).total_seconds() / 86400.0)  # noqa: E731
    for event_id, outcome in explicit:
        if outcome is None:
            continue
        target = no if outcome[0] == "disliked" else yes
        for tag in bags.get(event_id, ()):
            target[tag] += pecking.decay_factor(age(outcome[1]))
    for r in passed:
        for tag in bags.get(r["event_id"], ()):
            no[tag] += engagement.IMPLICIT_CONFIDENCE_PASS * pecking.decay_factor(age(r["at"]))
    return Habits(dict(yes), dict(no))


# A tag on this share of the upcoming events or more says nothing about why one card is
# here: "in person" rides on 69% of the dev feed (2026-11-18), so "You often pass on
# in-person events" was true of anyone who passed anything. Such a tag still counts in
# the score (a student who picked In person does want fewer online events), but no
# reason names it, as the deck's chips leave it out.
UBIQUITOUS_SHARE = 0.6
# ... of a catalogue at least this large: in a handful of events (a fresh deploy, a test)
# one tag on most of them is chance, not a fact about the campus.
UBIQUITOUS_MIN_EVENTS = 50
COMMON_TAGS_SQL = f"""
WITH up AS (SELECT e.id FROM events_effective e WHERE {db.UPCOMING} AND {db.VISIBLE})
SELECT t.tag_slug FROM event_effective_tags t JOIN up ON up.id = t.event_id
GROUP BY t.tag_slug
HAVING count(*) >= %(share)s * (SELECT count(*) FROM up) AND (SELECT count(*) FROM up) >= %(least)s
"""


def common_tags(conn) -> frozenset[str]:
    """The taxonomy tags on at least UBIQUITOUS_SHARE of the upcoming, visible events
    (none while there are fewer than UBIQUITOUS_MIN_EVENTS of them)."""
    return frozenset(r["tag_slug"] for r in conn.execute(
        COMMON_TAGS_SQL, {"share": UBIQUITOUS_SHARE, "least": UBIQUITOUS_MIN_EVENTS}))


# -- reasons ---------------------------------------------------------------------------------

# What each reason says, in the user's words; the kinds are EventCard.reason's enum.
# Which reasons a card shows, and in what order, is the score's own breakdown
# (pecking.attribution): every line is a term of the number the feed sorts by, with
# its weight. These are display knobs only: a term must carry this share of the
# card's strongest term to be listed, and the sheet lists at most this many of each sign.
SHOWN_SHARE = 0.1
MAX_PULLING = 4
MAX_HOLDING = 2
# How much history a term must rest on before it speaks for the user. "You like" needs
# about one heart or save on events carrying the tag (Habits.yes, faded by age); "You
# often pass on" about two Not for me's or three cards passed over (Habits.no: a pass
# counts 0.7). Looks alone (a card seen 0.4, read longer, faded by age; the term's
# `evidence`, pecking.Tastes.weight) are worded as looks: "You've been looking at" past
# SURE_LIKE of them, "You've scrolled past" for cards seen and left alone. Below that,
# a first guess. A profile pick is not history and never counts.
SURE_LIKE = 0.9    # about one heart (Habits.yes), or a few long looks (evidence)
SURE_OFTEN = 1.8   # about two Not for me's, or three cards passed over
# A taste term reads as the profile's ("You asked for ...") when the picks account for at
# least this share of the user's own part of it, in the same direction as the term.
PROFILE_SHARE = 0.5

# What each part of the ranking is, for the line under a reason in the sheet.
PART_DETAIL = {
    "for-you": "From your hearts and saves, and from the cards you lingered on or passed.",
    "for-you-looks": "From the cards like this you read or opened. A heart tells the feed more than a look.",
    "for-you-thin": "A first guess from the few cards like this you spent time on. A heart tells the feed more than a look.",
    "popular": "What students here tend to save, standing in while your own history says little.",
    "held-back-own": "From the cards like this that you passed on or turned down.",
    "held-back-thin": "A first guess from the few cards like this you passed on. Not for me counts more than a pass.",
    "held-back-looks": "From the cards like this you saw and left alone. Looking counts a little; Not for me counts more.",
    "held-back-crowd": "Students here rarely save these, and your own history does not say otherwise.",
    "profile": "From your profile",
    "for-you-profile": "From your profile and your hearts and saves.",
    "held-back-profile": "From your profile and the cards like this that you passed on or turned down.",
    "audience": "From your profile: you said who you are, and this is aimed at someone else.",
    "soon":"Sooner events rank a little higher; the lift fades over about a week.",
    "far": "Events more than a month away rank a little lower until they come closer.",
    "people-like-you": "People whose choices look like yours saved it.",
    "friends": "Friends see each other's Going. Events your friends are going to rank a little higher.",
    "explore": "Every few cards, the feed shows a kind of event you have not said much about yet, so it can notice a new interest.",
    "explore-start": "Until it knows your taste, the feed starts you on a mix of kinds of events. A heart or a Not for me teaches it fastest.",
    "popular-slot": "Every few cards, the feed shows what students here save most.",
}


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


def _friends_going(friends: list[dict]) -> str:
    """'@maya is going', '@maya and @sam are going', '@maya and 2 friends are going':
    usernames with their @, as the card's own friends line writes them (frontend
    format.js friendsGoingText, "@maya going"), so the two never name one friend two ways."""
    names = [f"@{f['username']}" for f in friends if f.get("username")]
    if len(names) != len(friends) or not names:
        return "Friends are going"
    if len(names) == 1:
        return f"{names[0]} is going"
    if len(names) == 2:
        return f"{names[0]} and {names[1]} are going"
    return f"{names[0]} and {len(names) - 1} friends are going"


# A source's display name is its target's `label` in contracts/fixtures/targets.json,
# the file the frontend reads too (format.js sourceLabel), so a card and the words about
# it never name one school two ways.
TARGETS_FILE = taxonomy.CONTRACTS_DIR / "fixtures" / "targets.json"
# Events an admin types in by hand (main.MANUAL_SOURCE_ID) are the app's own.
MANUAL_SOURCE_ID = "manual"
MANUAL_SOURCE_LABEL = "Yardbird"


@functools.cache
def _target_labels() -> dict[str, str]:
    """{source_id: label} from the targets file, read once: it changes only with a deploy.
    An unreadable file names every source from its id rather than failing a request."""
    try:
        targets = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("source labels: cannot read %s; sources are named from their ids", TARGETS_FILE)
        return {}
    return {t["source_id"]: t["label"] for t in targets
            if isinstance(t, dict) and t.get("source_id") and t.get("label")}


def source_label(source_id: str) -> str:
    """The name users see for a source: its label in targets.json, "Yardbird" for
    hand-added events, else the id title-cased ("harvard_gsd" -> "Harvard Gsd") for a
    source no target lists any more."""
    if source_id == MANUAL_SOURCE_ID:
        return MANUAL_SOURCE_LABEL
    return _target_labels().get(source_id) or " ".join(w.capitalize() for w in source_id.split("_"))


KEYWORD_LABELS_SQL = "SELECT slug, label FROM keywords WHERE slug = ANY(%(slugs)s)"
# The descriptions of the events that carry some keywords, for keyword_case.
KEYWORD_TEXT_SQL = """
SELECT ek.keyword_slug AS slug, left(e.description, 4000) AS text
FROM event_keywords ek JOIN events_effective e ON e.id = ek.event_id
WHERE ek.keyword_slug = ANY(%(slugs)s) AND e.description IS NOT NULL
"""
ALL_TEXT_SQL = "SELECT left(description, 4000) AS text FROM events WHERE description IS NOT NULL"
# Keyword labels are stored lower-case (app/keywords.py normalizes them), so a reason
# read "events about peabody museum". keyword_case gives a label capitals only when it is
# a name: the events carrying it write it capitalized in the middle of a sentence ("at the
# Peabody Museum"), and no description anywhere writes it in lower case ("Department of
# Physics" is capitalized, but "the physics of" elsewhere says physics is a plain word).
# Once per label per process: a label changes only when the classifier runs.
_KEYWORD_CASE: dict[str, str] = {}
# What ends a sentence or a list item: a word after one is capitalized for that reason.
_SENTENCE_END = set(".!?:;•-–—|\"'(")
# How many times the events carrying a one-word keyword must write it capitalized
# mid-sentence. On the dev data (2026-11-18) this names 29 of 218 labels: Russia, China,
# Python, STEM, Peabody Museum, Henry David Thoreau and the like right, and a few plain
# words that only ever appear inside names there wrong ("Statistics", "Social Policy"):
# rarer and milder than every name in lower case.
KEYWORD_NAME_MIN = 2
# Addresses in descriptions: their lower-case words ("harvard.edu/ukraine") say nothing about case.
_ADDRESS = re.compile(r"\S+://\S+|www\.\S+|\S+@\S+|\S+\.(?:edu|com|org|gov|net)\S*")


def _cased_word(word: str) -> bool:
    """A word written in a case worth copying: lower, Capitalized, or a short acronym
    ("AI", "MIT"); never a long word in capitals, which is shouting, not a name."""
    return word.islower() or word[:1].isupper() and (word[1:].islower() or not word[1:].isalpha()) \
        or (word.isupper() and len(word) <= 4)


def _phrase(label: str, flags: int = 0) -> re.Pattern:
    return re.compile(r"(?<![\w/.@-])" + r"\s+".join(map(re.escape, label.split())) + r"(?![\w/@-])", flags)


def keyword_case(conn, labels: dict[str, str]) -> dict[str, str]:
    """{slug: label} with a label that is a name in its capitals (see _KEYWORD_CASE); the
    stored label otherwise. A failure leaves the stored labels as they are."""
    todo = [slug for slug in labels if slug not in _KEYWORD_CASE]
    if todo:
        try:
            texts: dict[str, list[str]] = defaultdict(list)
            for r in conn.execute(KEYWORD_TEXT_SQL, {"slugs": todo}):
                texts[r["slug"]].append(_ADDRESS.sub(" ", r["text"]))
            named: dict[str, str] = {}
            for slug in todo:
                label = labels[slug]
                seen: dict[str, int] = defaultdict(int)
                for text in texts.get(slug, ()):
                    for m in _phrase(label, re.IGNORECASE).finditer(text):
                        found = " ".join(m.group(0).split())
                        before = text[:m.start()].rstrip()
                        if before and before[-1] not in _SENTENCE_END and all(map(_cased_word, found.split())):
                            seen[found] += 1
                best = max(seen, key=lambda s: (seen[s], s == label), default=label)
                # A single word twice at least: one heading-like "Wealth Management" does not
                # make "wealth" a name. Several words capitalized together once do ("Henry
                # David Thoreau").
                need = 1 if len(label.split()) > 1 else KEYWORD_NAME_MIN
                if best != label and seen[best] >= need and seen[best] > seen.get(label, 0):
                    named[slug] = best
            if named:
                corpus = "\n".join(_ADDRESS.sub(" ", r["text"]) for r in conn.execute(ALL_TEXT_SQL))
                plain = {label.casefold() for label in labels.values()}
                lower = re.compile(r"(?<![\w/.@-])(" + "|".join(
                    r"\s+".join(map(re.escape, labels[s].split())) for s in named) + r")(?![\w/@-])")
                plain = {" ".join(m.group(1).split()) for m in lower.finditer(corpus)} & plain
                named = {slug: cased for slug, cased in named.items() if labels[slug] not in plain}
        except Exception:
            log.exception("keyword case: descriptions unreadable; labels stay lower-case")
            return dict(labels)
        for slug in todo:
            _KEYWORD_CASE[slug] = named.get(slug, labels[slug])
    return {slug: _KEYWORD_CASE.get(slug, label) for slug, label in labels.items()}


def attribute_labels(conn, slugs) -> dict[str, tuple[str, str]]:
    """{slug: (kind, label)} for naming a bag's tags in words: a source, a taxonomy tag
    (category, subcategory or general: "evening", "in person"), a keyword (in the case
    its events write it, keyword_case)."""
    out: dict[str, tuple[str, str]] = {}
    taxonomy = db.tag_index(conn)
    keyword_slugs = []
    for slug in set(slugs):
        if slug.startswith(SOURCE_PREFIX):
            out[slug] = ("source", source_label(slug[len(SOURCE_PREFIX):]))
        elif slug in taxonomy:
            out[slug] = ("topic", taxonomy[slug]["label"])
        else:
            keyword_slugs.append(slug)
    if keyword_slugs:
        stored = {r["slug"]: r["label"] for r in conn.execute(KEYWORD_LABELS_SQL, {"slugs": keyword_slugs})}
        out.update({slug: ("keyword", label) for slug, label in keyword_case(conn, stored).items()})
    return out


# Words a label keeps capitalized inside a sentence.
PROPER_WORDS = {"Harvard", "MIT", "Boston", "Cambridge"}


def lower_first(label: str) -> str:
    """A taxonomy label inside a sentence: "Community & Civic" -> "community & civic",
    acronyms and proper names kept ("Harvard ID required" stays as it is)."""
    return " ".join(w if (len(w) > 1 and w.isupper()) or w in PROPER_WORDS else w.lower()
                    for w in label.split())


# The general tags whose label does not read as "<label> events" inside a sentence.
# "virtual" is the taxonomy's slug and label; the app says Online everywhere a user reads.
TAG_PHRASES = {
    "in-person": "in-person events",
    "virtual": "online events",
    "all-day": "all-day events",
    "multi-day": "multi-day events",
    "registration-required": "events that need registration",
    "walk-in": "walk-in events",
    "harvard-id-required": "events that need a Harvard ID",
    "open-to-public": "events open to the public",
    "food-provided": "events with food",
    "undergrads": "events for undergrads",
    "grad-students": "events for grad students",
    "faculty-staff": "events for faculty and staff",
    "alumni": "events for alumni",
    "families-kids": "events for families and kids",
}


def attribute_words(kind: str, label: str, slug: str | None = None) -> str:
    """A tag as the thing a user likes: "Harvard Kennedy School events", "evening events",
    "events for grad students", "events about machine learning". `kind` and `label` as
    attribute_labels gives them; `slug` picks a phrase from TAG_PHRASES when it has one."""
    if slug in TAG_PHRASES:
        return TAG_PHRASES[slug]
    if kind == "source":
        return f"{label} events"
    if kind == "topic":
        return f"{lower_first(label)} events"
    return f"events about {label}"   # a keyword, already in its sentence case (keyword_case)


def _far_off(start_time: datetime, now: datetime) -> str:
    """The horizon's term in words: "Starts in 6 weeks", "Starts in about 3 months"."""
    days = (start_time - now).total_seconds() / 86400.0
    if days < 56:
        return f"Starts in {round(days / 7)} weeks"
    return f"Starts in about {round(days / 30.4)} months"


def _starts(start_time: datetime, now: datetime) -> str:
    """The clock's term in words, by the campus calendar: "Starts in 3 hours" for an
    event later today, then "Starts tomorrow", "Starts in 4 days". (It said "Starts within
    a day" for anything under 24 hours, this evening and tomorrow afternoon alike.)"""
    hours = (start_time - now).total_seconds() / 3600.0
    if hours <= 0:
        return "Happening now"
    days = (start_time.astimezone(tagging.LOCAL_TZ).date() - now.astimezone(tagging.LOCAL_TZ).date()).days
    if days <= 0:
        if hours < 1:
            return "Starts within the hour"
        return f"Starts in {int(hours)} {'hour' if int(hours) == 1 else 'hours'}"
    return "Starts tomorrow" if days == 1 else f"Starts in {days} days"


def _reason(kind: str, text: str, detail: str | None, tags: list[str] = (), *,
            weight: float | None, count: int | None = None) -> dict:
    return {"kind": kind, "label": text, "summary": text, "detail": detail, "tags": list(tags),
            "count": count, "weight": None if weight is None else round(weight, 4)}


def _is_stated(term: dict) -> bool:
    """Whether the profile's picks are what a taste term mostly says: their share points
    the same way as the term and as the user's own part of it, and is at least
    PROFILE_SHARE of that own part (the rest is the user's history)."""
    stated, own, value = term.get("stated", 0.0), term["own"], term["value"]
    return stated * value > 0 and stated * own > 0 and abs(stated) >= PROFILE_SHARE * abs(own)


def _asked_fewer(term: dict) -> bool:
    """Whether a taste term lowers the card and the profile's "Less of" is part of why:
    the term and its stated share are both below zero."""
    return term.get("part") == "taste" and term["value"] < 0 and term.get("stated", 0.0) < 0


def explain(terms: list[dict], *, labels: dict[str, tuple[str, str]], start_time, now: datetime,
            neighbour_count: int = 0, friends: list[dict] = (), common: frozenset[str] = frozenset()) -> list[dict]:
    """A card's reasons: its score's terms (pecking.attribution), each in words, with its
    weight, the number of score points it adds or takes away. Strongest pull first, then
    what holds the card back. A tag's term reads as the profile's when the picks say most
    of it ("You asked for arts & culture events"), else as the user's own taste or the
    crowd's, whichever share is larger, and the user's own in words as sure as the history
    behind it and of its kind (_term_reason); the clock, the neighbours and the friends
    going (named from `friends`, the card's friends_going) are their own terms. A tag in
    `common` (common_tags: on most upcoming events) is never a reason. Nothing here
    decides what matters: the breakdown does, and these only phrase it."""
    # Which terms are listed is decided on their rounded weights first, so only those get
    # words (a card has about ten terms and shows a few). Ties keep the terms' order.
    # A term the profile's "Less of" pushes down is always listed, first among what holds
    # the card back, however small: the user asked for it, and a card that does not say
    # so reads as if the ask was ignored (review2 D1).
    shown = [(round(t["value"], 4), t) for t in terms
             if (t["part"] == "taste" and (t["tag"] not in common or _asked_fewer(t)))
             or t["part"] in ("neighbours", "friends", "audience") or (t["part"] == "time" and start_time is not None)]
    strongest = max((abs(w) for w, _ in shown), default=0.0)
    said = lambda t: _asked_fewer(t) or t["part"] == "audience"  # noqa: E731  what the profile holds back
    shown = [(w, t) for w, t in shown if abs(w) >= SHOWN_SHARE * strongest or (w < 0 and said(t))]
    pulling = sorted((s for s in shown if s[0] > 0), key=lambda s: -s[0])[:MAX_PULLING]
    holding = sorted((s for s in shown if s[0] < 0), key=lambda s: (not said(s[1]), s[0]))[:MAX_HOLDING]
    return [_term_reason(term, labels=labels, start_time=start_time, now=now,
                         neighbour_count=neighbour_count, friends=friends)
            for _, term in pulling + holding]


def _term_reason(term: dict, *, labels: dict[str, tuple[str, str]], start_time, now: datetime,
                 neighbour_count: int, friends: list[dict]) -> dict:
    """One score term as a CardReason (see explain)."""
    value = term["value"]
    if term["part"] == "time" and value < 0:
        return _reason("soon", _far_off(start_time, now), PART_DETAIL["far"], weight=value)
    if term["part"] == "time":
        return _reason("soon", _starts(start_time, now), PART_DETAIL["soon"], weight=value)
    if term["part"] == "neighbours":
        who = _people(neighbour_count) if neighbour_count else "People"
        return _reason("people-like-you", f"Saved by {who} with tastes like yours",
                       PART_DETAIL["people-like-you"], weight=value, count=neighbour_count or None)
    if term["part"] == "friends":
        return _reason("friends", _friends_going(list(friends)), PART_DETAIL["friends"],
                       weight=value, count=len(friends) or None)
    if term["part"] == "audience":
        what = attribute_words("topic", term["label"], slug=term["tag"])
        return _reason("profile", f"Aimed at {what.removeprefix('events for ')}", PART_DETAIL["audience"],
                       [term["tag"]], weight=value)
    tag = term["tag"]
    kind_label = labels.get(tag) or ("keyword", tag.replace("-", " "))
    what = attribute_words(*kind_label, slug=tag)
    own_led = abs(term["own"]) >= abs(term["crowd"])
    # How much history the term rests on, all of it and by kind (Habits). A term built
    # without the split (an older caller) reads all of its history as decisions.
    history = term.get("evidence", 0.0)
    said_yes, said_no = term.get("said_yes", history), term.get("said_no", history)
    # The profile pushes this term the way it points: it is the profile's when the picks
    # say most of it, and also when the user's own decisions on it are too few to speak
    # for them ("You asked for fewer career events" rather than "You've scrolled past
    # career events", which hid the ask behind a look).
    asks = term.get("stated", 0.0) * value > 0
    if asks and (_is_stated(term) or (value > 0 and said_yes < SURE_LIKE) or (value < 0 and said_no < SURE_OFTEN)):
        # "You asked for events for grad students", not "You picked Grad students": a pick
        # is a kind of event the user wants, worded the way "You asked for fewer" words it.
        text = f"You asked for {what}" if value > 0 else f"You asked for fewer {what}"
        kind, detail = "profile", PART_DETAIL["profile"]
    elif value > 0 and not own_led:
        kind, text, detail = "popular", f"Popular here: {what}", PART_DETAIL["popular"]
    elif value > 0 and said_yes >= SURE_LIKE:
        kind, text, detail = "for-you", f"You like {what}", PART_DETAIL["for-you-profile" if asks else "for-you"]
    elif value > 0 and history >= SURE_LIKE:
        kind, text, detail = "for-you", f"You've been looking at {what}", PART_DETAIL["for-you-looks"]
    elif value > 0:
        kind, text, detail = "for-you", f"You've shown some interest in {what}", PART_DETAIL["for-you-thin"]
    elif not own_led:
        kind, text, detail = "held-back", f"Rarely saved here: {what}", PART_DETAIL["held-back-crowd"]
    elif said_no >= SURE_OFTEN:
        kind, text, detail = "held-back", f"You often pass on {what}", PART_DETAIL["held-back-profile" if asks else "held-back-own"]
    elif said_no > 0:
        kind, text, detail = "held-back", f"You've passed over {what}", PART_DETAIL["held-back-thin"]
    else:
        kind, text, detail = "held-back", f"You've scrolled past {what}", PART_DETAIL["held-back-looks"]
    return _reason(kind, text, detail, [tag], weight=value)


def _headline_kind(found: list[dict]) -> str | None:
    """EventCard.reason: what placed the card, the exploration pass or its strongest pull."""
    first = found[0] if found else None
    return first["kind"] if first and (first["weight"] is None or first["weight"] > 0) else None


# -- scores ----------------------------------------------------------------------------------

# Scores are rounded before anything sorts by them, so two cards whose sums differ only
# in floating-point noise tie and fall back to the soonest first, the same way every time.
SCORE_DIGITS = 9

# The horizon: an event more than HORIZON_DAYS out loses up to HORIZON_WEIGHT points,
# HORIZON_WEIGHT * (1 - e^-(days - HORIZON_DAYS) / HORIZON_SCALE_DAYS), taken from the
# clock's term (which then reads "Starts in about 3 months" as a reason holding the card
# back). The clock's own bonus (pecking.time_bonus) is worth nothing past a few weeks, so
# without this a strong taste put a gallery talk three months away 3rd on the deck
# (round 1, 2026-11-18): right as a match, wrong as something to do. match_score leaves
# the clock out, so a far event keeps its tier ("Top pick", whenever it is); only its
# place in the feed waits. 0 turns it off.
HORIZON_DAYS = 30.0
HORIZON_WEIGHT = 0.3
HORIZON_SCALE_DAYS = 30.0


def horizon_penalty(start_time: datetime | None, now: datetime) -> float:
    """The points an event this far out loses (see HORIZON_DAYS); 0 within the horizon."""
    if start_time is None or HORIZON_WEIGHT <= 0.0:
        return 0.0
    days = (start_time - now).total_seconds() / 86400.0 - HORIZON_DAYS
    return HORIZON_WEIGHT * (1.0 - math.exp(-days / HORIZON_SCALE_DAYS)) if days > 0 else 0.0


def _with_horizon(terms: list[dict], start_time: datetime | None, now: datetime) -> list[dict]:
    """The terms with the horizon's penalty taken from the clock's term (one added if the
    clock's bonus had faded to nothing), so they still sum to the score exactly."""
    far = horizon_penalty(start_time, now)
    if far > 0.0:
        clock = next((t for t in terms if t["part"] == "time"), None)
        if clock is None:
            clock = {"part": "time", "value": 0.0}
            terms.append(clock)
        clock["value"] -= far
    return terms


def _by_score(row: dict) -> tuple:
    return -row["score"], row["start_time"], row["id"]


# Who the user said they are (the questionnaire's "I'm a…", frontend profile.js AUDIENCE)
# and the audiences an event can be aimed at instead. An event for families and kids
# (a library's story time) is not for a student who said they are an undergrad or a grad
# student, however well its other tags fit: one led an undergrad's deck on "You like arts
# & culture events" (review2 P11, 2026-11-18). Such a card loses AUDIENCE_PENALTY points,
# says so ("Aimed at families and kids"), and is never a top pick or good match, unless
# the user's own hearts and saves are on events like it (Habits.yes, SURE_LIKE). Only
# families-kids so far: the other audience tags (alumni, faculty & staff) ride on many
# open talks in the dev data, so they say less about who an event is for.
AUDIENCE_WHO = frozenset({"undergrads", "grad-students", "faculty-staff", "alumni"})
AIMED_AT_OTHERS = ("families-kids",)
AUDIENCE_PENALTY = 0.5


def _aimed_elsewhere(bag, who: frozenset[str], did: Habits) -> str | None:
    """The audience tag (AIMED_AT_OTHERS) an event is aimed at instead of the user, or None:
    the user named who they are, the event names none of it, and their own decisions do
    not say they want such events anyway."""
    if not who or who & set(bag):
        return None
    return next((t for t in AIMED_AT_OTHERS if t in bag and did.yes.get(t, 0.0) < SURE_LIKE), None)


@dataclass
class _Scored:
    """What scoring a list leaves behind for the exploration pass."""
    state: TasteState
    similarity: dict
    weights: dict[str, float]
    bags: dict[int, list[str]]
    terms: dict[int, list[dict]]


def _score(conn, user_id: int, rows: list[dict], now: datetime | None) -> _Scored:
    """Score every row once, in place: `score` (the exact sum of its attribution terms,
    what the feed sorts by), `match_score` (the same without the clock's term: how well
    it fits, whenever it is), `reasons` and `reason`. When the profile has picks, each
    taste term also carries its `stated` share (in score points) and an `evidence` that
    counts the user's history alone, so a pick never reads as a habit."""
    state = taste_state(conn, user_id, now)
    sim = similarity(conn)
    weights = modifier_weights(db.tag_index(conn))
    scorer = Weighted(state.tastes, weights)
    support = neighbour_support(conn, user_id, [r["id"] for r in rows])
    bags = {r["id"]: bag_of_row(r) for r in rows}
    labels = attribute_labels(conn, {t for bag in bags.values() for t in bag})
    did = habits(conn, user_id, state.now)
    common = common_tags(conn)
    picks = state.tastes is not state.revealed
    less = frozenset(profile_bag(state.profile, less=True))
    who = frozenset(t for t in state.profile.get("tags", ()) if t in AUDIENCE_WHO)
    terms_by_id: dict[int, list[dict]] = {}
    for r in rows:
        bag = bags[r["id"]]
        friends = list(r.get("friends_going_json") or [])
        weight, count = support.get(r["id"], (0.0, 0))
        terms = pecking.attribution(bag, scorer, start_time=r["start_time"], now=state.now,
                                    support=weight, friends=len(friends), similarity=sim)
        terms = _with_horizon(terms, r["start_time"], state.now)
        aimed = _aimed_elsewhere(bag, who, did)
        if aimed:
            terms.append({"part": "audience", "tag": aimed, "label": labels.get(aimed, ("topic", aimed))[1],
                          "value": -AUDIENCE_PENALTY})
        # What keeps this card out of the top tiers (match_tier_capped): a "Less of" pick it
        # carries that the user's own hearts and saves do not overrule, and an audience
        # that is not the user's.
        r["held"] = sorted({t for t in bag if t in less and did.yes.get(t, 0.0) < SURE_LIKE} | ({aimed} if aimed else set()))
        for t in terms:
            if t["part"] == "taste":
                if picks:
                    a = state.tastes(t["tag"])
                    t["stated"] = t["value"] * state.stated_share(t["tag"]) / a
                    t["evidence"] = state.revealed.weight(t["tag"])
                t["said_yes"], t["said_no"] = did.yes.get(t["tag"], 0.0), did.no.get(t["tag"], 0.0)
        terms_by_id[r["id"]] = terms
        r["score"] = round(sum(t["value"] for t in terms), SCORE_DIGITS)
        r["match_score"] = round(sum(t["value"] for t in terms if t["part"] != "time"), SCORE_DIGITS)
        r["reasons"] = explain(terms, labels=labels, start_time=r["start_time"], now=state.now,
                               neighbour_count=count, friends=friends, common=common)
        r["reason"] = _headline_kind(r["reasons"])
    return _Scored(state, sim, weights, bags, terms_by_id)


def score_rows(conn, user_id: int, rows: list[dict], now: datetime | None = None) -> list[dict]:
    """Pecking Order's scores without the exploration pass: the hook the assistant's
    taste channel and the daily picks share with the feed (app/assistant.py). Returns copies of
    `rows`, each with `score` (the exact sum of its attribution terms, rounded to 1e-9),
    `match_score` (the same without the clock), `reasons` (CardReason dicts, as
    to_event_card emits them), `reason` and `held` (the tags that keep it out of the top
    tiers: a "Less of" pick the user's own saves do not overrule, an audience not
    theirs), best first, ties soonest then by id. Rows need what db.feed_rows returns:
    id, start_time, source_id, tags_json, keywords_json, friends_going_json."""
    out = [dict(r) for r in rows]
    if out:
        _score(conn, user_id, out, now)
    return sorted(out, key=_by_score)


# -- match tiers -----------------------------------------------------------------------------

# EventCard.match (contracts/openapi.yaml, decision 0008): how well a card fits, from its match_score
# (the score without the clock) placed among this user's own upcoming undecided cards,
# so the top picks are each user's best few: a picky user's and a newcomer's alike, never
# one fixed cut that hides most of one catalogue and none of another. The floors keep a
# top or good tier from meaning nothing when the best this user has is lukewarm, and
# `low` from naming a card that is merely average.
#
# Cards are placed by (match_score, score): equal fits (cards with the same tags score
# exactly alike) are ordered by the whole score, i.e. sooner first, so a tier holds its
# share of cards and no more. Cut on match_score alone, ties at the cut-off all came in:
# a profile-only student with broad picks had 65 "top" of 249 (dev, 2026-11-18).
#
# `low` ("Less your thing") is at most the worst MATCH_LOW_PERCENT, and only below
# MATCH_LOW_BELOW. Below the absolute floor alone it covered 65-95% of the feed for
# anyone who had passed over many cards (a heavy passer: 204 of 226; a student with ten
# hearts and ten passes: 89 of 136), because every pass pushes the cards like it below
# zero; a label on most of the list says nothing.
MATCH_TOP_PERCENT = 10      # the best 10% of the undecided cards ...
MATCH_TOP_MIN = 3           # ... but at least three
MATCH_GOOD_PERCENT = 35     # top and good together: the best 35%
MATCH_LOW_PERCENT = 25      # low: at most the worst quarter
MATCH_TOP_FLOOR = 0.20      # a top pick scores above this however few cards there are
MATCH_GOOD_FLOOR = 0.05     # and a good match above this
MATCH_LOW_BELOW = -0.20     # and a poor match below this


def match_key(row: dict) -> tuple[float, float]:
    """Where a card stands for its tier: its match_score, then its whole score."""
    return row["match_score"], row["score"]


def _key(value) -> tuple[float, float]:
    """A match_key, or a bare match score (no tie-break)."""
    return tuple(value) if isinstance(value, (tuple, list)) else (float(value), 0.0)


def _ceil_percent(n: int, percent: int) -> int:
    return -(-n * percent // 100)   # integer ceil: 0.1 * 30 is not 3 in floats


def match_thresholds(keys, held=()) -> tuple[tuple, tuple, tuple]:
    """(top, good, low) cut-offs from the user's undecided cards' match_keys (or bare
    match scores): the key of the k-th best for top (k = MATCH_TOP_PERCENT of them, at
    least MATCH_TOP_MIN) and good (MATCH_GOOD_PERCENT), of the k-th worst for low
    (MATCH_LOW_PERCENT). The last card stands in for a k past the end. With no undecided
    cards at all, the floors alone decide (match_tier). `held` are the keys of the cards
    that cannot be top or good (match_tier's `held`): they count toward how many cards k
    is a share of, and toward the low cut, but the top and good places go to the best of
    the rest, so a user who asked for fewer of one kind still has a tenth of their feed
    as top picks, never one of that kind."""
    free = sorted((_key(k) for k in keys), reverse=True)
    best = sorted(free + [_key(k) for k in held], reverse=True)
    n = len(best)
    if n == 0:
        return (MATCH_TOP_FLOOR, -math.inf), (MATCH_GOOD_FLOOR, -math.inf), (MATCH_LOW_BELOW, math.inf)
    k_top = max(MATCH_TOP_MIN, _ceil_percent(n, MATCH_TOP_PERCENT))
    k_good = max(1, _ceil_percent(n, MATCH_GOOD_PERCENT))
    k_low = _ceil_percent(n, MATCH_LOW_PERCENT)
    low = best[n - k_low] if k_low else (-math.inf, -math.inf)
    if not free:
        return (math.inf, math.inf), (math.inf, math.inf), low
    return free[min(k_top, len(free)) - 1], free[min(k_good, len(free)) - 1], low


def match_tier(key, top, good, low=(MATCH_LOW_BELOW, math.inf), *, held: bool = False) -> str:
    """'top', 'good', 'fair' or 'low' for one card (its match_key, or a bare match score)
    against the user's cut-offs: at or past a cut-off, and past its floor. A `held` card
    (score rows' `held`: it carries a "Less of" pick the user's own saves do not overrule,
    or is aimed at another audience) is at best 'fair': "Good match, close to what you
    like" over a why box that says "You asked for fewer career fair events" contradicted
    itself, and a stated "Less of" barely moved a tier on its own (review2 P5)."""
    key, top, good, low = _key(key), _key(top), _key(good), _key(low)
    if key >= top and key[0] > MATCH_TOP_FLOOR and not held:
        return "top"
    if key >= good and key[0] > MATCH_GOOD_FLOOR and not held:
        return "good"
    if key <= low and key[0] < MATCH_LOW_BELOW:
        return "low"
    return "fair"


# -- the ranked feed -------------------------------------------------------------------------

# Score points a card loses per unit of resemblance to the cards just placed (pecking.vary);
# the package's knob, so the feed and the synthetic harness use the same one.
VARY_WEIGHT = pecking.DEFAULT.vary_weight


def _is_decided(row: dict) -> bool:
    """Hearted or saved: what the deck hides (frontend hideDecided). Not for me is
    already out of the feed."""
    return bool(row.get("liked")) or (row.get("rsvp_status") or "none") != "none"


# A listing whose title says the event will not happen ("Postponed: Vertex
# Pharmaceuticals ...", seen on the dev feed 2026-11-18). It stays in the feed, so a
# student who saved it sees the news, but the feed never recommends it: it goes after
# every other undecided card, tier low. The assistant leaves such listings out the same
# way (app/assistant.py _is_called_off).
_CALLED_OFF = re.compile(r"^\W*(?:postponed|cancell?ed)\b", re.I)


def called_off(row: dict) -> bool:
    return bool(_CALLED_OFF.match(row.get("title") or ""))


def distinct_rows(rows: list[dict]) -> list[dict]:
    """One row per event a student would call the same (db.twins: titles that say the same
    thing, starting in the same minute), the copy the user decided on first, else the
    more specific source, else the lowest id; order is kept. db.feed_rows already leaves
    the extra copies out; this keeps rows from anywhere else to the same rule."""
    return db.distinct_cards(rows)


def _typical_by_category(rows: list[dict], scores: dict[int, float], category_of) -> dict[str, float]:
    """The crowd's mean score over each category's rows: the spread's fallback
    weight for a category slug the crowd table has no entry for. (The best row's
    score would say more about that row's other tags than about the category.)"""
    total: dict[str, float] = {}
    count: dict[str, int] = {}
    for r in rows:
        cat = category_of(r)
        if cat is not None:
            total[cat] = total.get(cat, 0.0) + scores.get(r["id"], 0.0)
            count[cat] = count.get(cat, 0) + 1
    return {cat: total[cat] / count[cat] for cat in total}


# The crowd's slot ("Popular on campus") takes only an event at least this many people
# have saved (an RSVP, Going or Maybe, or a heart that still stands): on the dev data
# (2026-11-18) the most-saved upcoming events had 3 to 5.
POPULAR_MIN_SAVES = 3
# The newcomer slot ("Something different for you") explores a category only when it has
# at least this many cards left: a category of one is the same card for everyone.
EXPLORE_MIN_EVENTS = 3
SAVES_SQL = f"""
SELECT event_id, count(*) AS n FROM ({POSITIVE_PAIRS_SQL}) p GROUP BY event_id
"""


def popularity(conn, event_ids: list[int]) -> dict[int, int]:
    """{event_id: how many people saved it}: an RSVP (Going or Maybe) or a heart that
    still stands, each person once."""
    if not event_ids:
        return {}
    return {r["event_id"]: int(r["n"]) for r in conn.execute(SAVES_SQL, {"ids": sorted(set(event_ids))})}


def ranked(conn, user_id: int, rows: list[dict], now: datetime | None = None) -> list[dict]:
    """The feed rows in Pecking Order, each saying why it is where it is: ranked_page's
    rows (each also carrying `score`, `match_score` and `match`)."""
    return ranked_page(conn, user_id, rows, now)[0]


def ranked_page(conn, user_id: int, rows: list[dict], now: datetime | None = None, *,
                tier_rows: list[dict] | None = None) -> tuple[list[dict], bool]:
    """The feed rows in Pecking Order, and whether the user is personalized.

    The order is the score (score_rows: the user's tastes with their profile's picks,
    shrunk toward the crowd's, with the co-occurrence discount, plus the clock's small
    bonus, the neighbours who saved the event and the friends going to it). Then the
    exploration pass on top, over the cards the user has not decided on: a user with no
    evidence and no picks gets categories spread by the crowd's taste for them
    (pecking.spread); anyone else gets variety over what the cards' scores rest on
    (pecking.vary) and every fifth card near the top given to a category the ranker
    knows least about or to the crowd's best pick (pecking.explore_slots). Each row
    leaves with `reasons` (CardReason, strongest first), `reason` (the first's kind),
    `score`, `match_score` and `match` (its tier, None for a user who is not
    personalized). The tiers are cut from `tier_rows` when given (the unfiltered feed,
    so a filtered request tiers its cards the way the whole feed does), else `rows`; a
    `held` card is at best fair (match_tier). Two copies of one event (distinct_rows)
    leave as one card, and a listing that says it was called off (called_off) goes
    after every other undecided card, tier low.
    """
    rows = distinct_rows(rows)
    scored_info = _score(conn, user_id, rows, now)
    state, terms = scored_info.state, scored_info.terms
    scored = sorted(rows, key=_by_score)
    # The exploration pass works on the cards the user has not decided on. The deck hides
    # decided ones (hearted or saved), so picks spaced among them would bunch at the top
    # of what the user actually sees: a user with twenty hearts on one school's events
    # saw three other schools' events first. Decided cards go back afterwards, at their
    # score's place, for the pages that list them.
    decided = {r["id"] for r in scored if _is_decided(r)}
    off = {r["id"] for r in scored if r["id"] not in decided and called_off(r)}
    ordered = [r for r in scored if r["id"] not in decided and r["id"] not in off]
    before = {row["id"]: i for i, row in enumerate(ordered)}
    # Each card's category, the facet the exploration pass reads over and over, once.
    categories = {row["id"]: primary_category(row) for row in ordered}
    category_of = lambda row: categories[row["id"]]  # noqa: E731
    # The crowd's score for every row, once: what the spread and the crowd-pick slot read.
    pop = state.population
    crowd_scores: dict[int, float] = {}
    if pop:
        crowd_tastes = pecking.Tastes(pecking.Totals(), population=pop)
        crowd_tastes = Weighted(crowd_tastes, scored_info.weights)
        crowd_scores = {r["id"]: pecking.score(scored_info.bags[r["id"]], crowd_tastes, scored_info.similarity)
                        for r in ordered}
    slots: dict[int, str] = {}
    saves: dict[int, int] = {}
    starting = not pecking.has_evidence(state.stated_totals)
    if starting:
        # No evidence at all, explicit or implicit, and no picks: slots go to categories
        # by the crowd's typical score for the category's events (equal shares when
        # there is no crowd table yet). The spread IS this feed's exploration: every
        # category keeps a floor share, so the newcomer slot below would only
        # duplicate it.
        # Shares follow the crowd's taste for the category itself (its slug's entry in
        # the crowd table, which moves only at the nightly pass, so the mix of a
        # no-history feed is steady between passes); the crowd's mean score over the
        # category's current events is the fallback for a slug the table lacks.
        typical = _typical_by_category(ordered, crowd_scores, category_of) if crowd_scores else {}
        weight = (lambda c: pop.get(c, typical.get(c, 0.0))) if (pop or typical) else None  # noqa: E731
        ordered = pecking.spread(ordered, category_of, weight=weight)
    else:
        # Variety over everything the scores rest on (pecking.vary): the longer a run of
        # cards resting on the same tastes (one school, one topic, one keyword), the
        # more a good card resting on something else is worth, so a few hearts on one
        # school's events do not make the feed that school alone. The scores decide
        # what comes in, so what the user keeps turning down is not pulled in.
        ordered = pecking.vary(ordered, lambda row: row["score"],
                               lambda row: pecking.drivers(terms.get(row["id"], ())), weight=VARY_WEIGHT)
        # And every fifth card near the top is a newcomer, alternating a category the
        # ranker knows least about with the crowd's best remaining pick. A category the
        # profile names, either way, is not ignorance: the user said what they think.
        # The crowd's slot says "Popular on campus", so it only takes an event people here
        # have saved (POPULAR_MIN_SAVES) and that is not a poor match for this user or one
        # they asked for fewer of; with none such, the slot is the next card by score.
        # (It took the crowd's best tag score over everything left, and put an online info
        # session nobody had saved, scoring -0.73 for this user, 10th on the deck as
        # "Popular on campus", review2 P7.) The newcomer slot the same way leaves out a
        # poor match, and a category with fewer than EXPLORE_MIN_EVENTS cards, whose one
        # wellness event was every user's fifth card (review2 P13).
        saves = popularity(conn, [row["id"] for row in ordered])
        welcome = lambda row: row["match_score"] > MATCH_LOW_BELOW and not row["held"]  # noqa: E731
        crowd = ((lambda row: crowd_scores.get(row["id"], 0.0)
                  if saves.get(row["id"], 0) >= POPULAR_MIN_SAVES and welcome(row) else None)
                 if crowd_scores else None)
        sizes: dict[str | None, int] = defaultdict(int)
        for row in ordered:
            sizes[category_of(row)] += 1
        explore_facet = lambda row: (category_of(row) if sizes[category_of(row)] >= EXPLORE_MIN_EVENTS  # noqa: E731
                                     and welcome(row) else None)
        named = set(state.profile.get("categories", ())) | set(state.profile.get("less_categories", ()))
        known = lambda category: 1.0 if category in named else state.revealed.familiarity(category, state.now)  # noqa: E731
        ordered = pecking.explore_slots(ordered, explore_facet, crowd=crowd, known=known,
                                        mark=lambda row, kind: slots.__setitem__(row["id"], kind))
    for i, row in enumerate(ordered):
        # A card an exploration slot chose says so, first, with how far it moved: that is
        # what put it here. The crowd's slot says it is popular, the newcomer slot that it
        # is a kind of event the user has said little about, and on a feed with no
        # evidence yet a card the category spread pulled up says it is part of the
        # starting mix. A card `vary` moved up says nothing extra: it rests on different
        # tastes than the cards just above it, and its own reasons say which. (Until
        # 2026-11-18 every card moved two places was "Something different for you",
        # which a career student read on the career fair they had picked.) One that
        # merely drifted up when others were delayed says nothing either, and neither does
        # a newcomer pick whose strongest pull is the user's own profile: an exhibition
        # about Adam Smith (academic, the slot's unknown category) that also carries the
        # Arts & Culture they picked read "Something different for you", then "You asked
        # for arts & culture events".
        moved = before[row["id"]] - i
        slot = slots.get(row["id"])
        picked = bool(row["reasons"]) and row["reasons"][0]["kind"] == "profile"
        if moved >= 2 and slot == "crowd":
            n = saves.get(row["id"], 0)
            row["reasons"] = [_reason("popular", "Popular on campus",
                                      f"Saved by {_people(n)} here. Moved up {moved} places. {PART_DETAIL['popular-slot']}",
                                      weight=None, count=n),
                              *row["reasons"]]
        elif moved >= 2 and category_of(row) is not None and (starting or (slot == "new" and not picked)):
            label, detail = (("A mix to learn your taste", PART_DETAIL["explore-start"]) if starting
                             else ("Something different for you", PART_DETAIL["explore"]))
            row["reasons"] = [_reason("explore", label, f"Moved up {moved} places. {detail}",
                                      [category_of(row)], weight=None),
                              *row["reasons"]]
        row["reason"] = _headline_kind(row["reasons"])
    ordered += [r for r in scored if r["id"] in off]
    for i, row in enumerate(scored):
        if row["id"] in decided:
            ordered.insert(min(i, len(ordered)), row)

    personal = state.personalized
    if not personal:
        for row in ordered:
            row["match"] = None
    else:
        # The top and good places go to the cards that can hold them (not `held`), as many
        # as the whole feed's shares; the low cut is taken among them all (match_thresholds).
        pool = ([r for r in ordered if not _is_decided(r) and r["id"] not in off] if tier_rows is None
                else [r for r in score_rows(conn, user_id, distinct_rows(tier_rows), state.now)
                      if not _is_decided(r) and not called_off(r)])
        top, good, low = match_thresholds([match_key(r) for r in pool if not r["held"]],
                                          held=[match_key(r) for r in pool if r["held"]])
        for row in ordered:
            row["match"] = "low" if row["id"] in off else match_tier(match_key(row), top, good, low,
                                                                       held=bool(row["held"]))
    return ordered, personal


# -- rebuild and check -----------------------------------------------------------------------

# Every pair with implicit signals, with its explicit outcome (if any) joined on, so
# one query says both what the engagement was and whether an explicit action owns it.
IMPLICIT_SQL = f"""
SELECT {_PAIR_COLUMNS}, ps.impressions, ps.dwell_ms, ps.details, ps.links, ps.passes,
       ps.rank_sum, ps.rank_n, ps.last_at
FROM (SELECT user_id, event_id FROM pair_signals) p
{_PAIR_JOINS}
JOIN pair_signals ps ON ps.user_id = p.user_id AND ps.event_id = p.event_id
WHERE %(user_id)s::int IS NULL OR p.user_id = %(user_id)s
ORDER BY p.user_id, p.event_id
"""
# The users whose profile states anything, for the neighbours (see offline).
PROFILES_SQL = "SELECT id, profile FROM users WHERE profile <> '{}'::jsonb ORDER BY id"


def value_history(conn, user_id: int | None = None, weights: dict | None = None):
    """Everything the totals are made of, {user_id: [(value, when, confidence, bag)]}:
    the explicit outcomes (latest action per pair, confidence 1), and for pairs no
    explicit outcome owns the implicit pseudo-outcome from the pair's aggregates
    under the current engagement weights. Not the profile's picks: those are entered
    at read time (taste_state). Also returns, for every pair with signals, what its
    applied_* columns should say ({(user, event): (v, conf, at) or None}), so a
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
    return out, applied


def _users_with_totals(conn, user_id: int | None) -> set[int]:
    sql = "SELECT user_id FROM user_stats" + (" WHERE user_id = %(user_id)s" if user_id is not None else "")
    return {r["user_id"] for r in conn.execute(sql, {"user_id": user_id})}


def rebuild(conn, user_id: int | None = None, now: datetime | None = None) -> dict:
    """Recompute and store the totals from the history tables and the signal
    aggregates, for one user or for everyone, and bring every pair's applied_*
    columns in line. A user who has totals but no outcomes left gets empty ones.
    The aggregates are re-derived from the raw signal log first (signals.recount), so
    a change to what counts as evidence reaches data recorded before it."""
    from . import signals  # late: signals imports this module

    now = _now(now)
    recounted = signals.recount(conn, user_id)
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
    return {"users": len(targets), "outcomes": sum(map(len, rows.values())), "signal_pairs": recounted,
            "as_of": now.isoformat()}


def profile_changed(conn, user_id: int, now: datetime | None = None) -> dict:
    """After PUT /me/profile. The picks are read with the profile itself (taste_state),
    so nothing stored depends on them; the user's totals are still rebuilt from their
    history, which purges the profile pseudo-outcome the totals carried before
    2026-11-18. Same transaction as the save, inside the route's savepoint."""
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


# -- the engagement model's retraining (Milestone 5) -----------------------------------------
#
# The nightly pass retrains the engagement model as a gated workflow, every stage in code:
#
#     data       FIT_SQL: every pair with evidence signals, cut at its decision
#     features   signals.aggregates_of -> engagement.features (inside fit and evaluate)
#     trigger    retrain only when the pairs changed since the last fit (new data), or forced
#     split      a fifth of the pairs held out, by a hash of the pair (engagement.is_holdout)
#     train      engagement.fit on the rest (keeps the priors under 300 pairs)
#     evaluate   held-out AUC and log loss of the fit, the serving weights and the priors
#     gate       engagement.validate: every check passes, or the serving weights stay
#     deploy     the fit's weights into signal_weights, which the feed reads
#     record     one engagement_models row per fit, deployed or rejected, with every metric
#
# docs/milestone5/ml-workflow.md describes the thresholds and why.

MODELS_SHOWN = 20


def fit_pairs(conn) -> list[tuple[str, dict, bool]]:
    """(pair key, aggregates, ended positive) for every pair the model can learn from."""
    rows = conn.execute(FIT_SQL, {"cap": engagement.DWELL_PAIR_CAP_MS, "grace": FIT_GRACE}).fetchall()
    from . import signals  # late: signals imports this module
    return [(f"{r['user_id']}:{r['event_id']}", signals.aggregates_of(r),
             (_resolve(r) or ("", None))[0] in ("going", "interested")) for r in rows]


def data_fingerprint(pairs: list[tuple[str, dict, bool]]) -> str:
    """A short digest of everything a fit would see: any new signal, decision or pair
    changes it. Equal fingerprints mean a refit would learn nothing new."""
    digest = hashlib.sha256()
    for key, agg, label in pairs:
        digest.update(json.dumps([key, agg, label], sort_keys=True, default=str).encode())
    return digest.hexdigest()[:16]


def _serving_weights(conn) -> dict[str, float]:
    from . import signals
    return signals.load_weights(conn)


def _deploy_weights(conn, weights: dict[str, float] | None, n_pairs: int, auc: float | None,
                    now: datetime) -> None:
    """Make `weights` the ones the feed reads; None puts the priors back (an empty table).
    The table is locked for the swap, so two writers at once (a manual rollback during the
    nightly pass) wait for each other instead of colliding; feed reads go on meanwhile."""
    conn.execute("LOCK TABLE signal_weights IN EXCLUSIVE MODE")
    conn.execute("DELETE FROM signal_weights")
    if weights is None:
        return
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO signal_weights (feature, weight, source, n_pairs, auc, updated_at)"
            " VALUES (%s, %s, 'learned', %s, %s, %s)",
            [(k, v, n_pairs, auc, now) for k, v in weights.items()])


def _json_safe(value):
    """NaN and infinity as null: JSON has no such numbers and Postgres refuses them, and a
    diverged fit (rejected by weights_sane) must still be recorded, not crash the pass."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _record_model(conn, *, status: str, reason: str, n_train: int, n_holdout: int, fingerprint: str,
                  weights: dict, metrics: dict, now: datetime) -> int:
    return conn.execute(
        "INSERT INTO engagement_models (trained_at, status, reason, n_train, n_holdout, data_fingerprint,"
        " weights, metrics, git_commit) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (now, status, reason, n_train, n_holdout, fingerprint, Jsonb(_json_safe(weights)),
         Jsonb(_json_safe(metrics)), os.environ.get("GIT_COMMIT", "unknown"))).fetchone()["id"]


def retrain(conn, now: datetime | None = None, *, force: bool = False,
            pairs: list[tuple[str, dict, bool]] | None = None) -> dict:
    """Retrain the engagement model if there is new data, and deploy it only if it passes
    the gate. Returns what happened: trained or not and why, and for a fit its status,
    registry id and held-out metrics. `pairs` replaces the database's (tests)."""
    now = _now(now)
    pairs = fit_pairs(conn) if pairs is None else pairs
    fingerprint = data_fingerprint(pairs)
    last = conn.execute("SELECT id, data_fingerprint FROM engagement_models ORDER BY id DESC LIMIT 1").fetchone()
    if not force and last is not None and last["data_fingerprint"] == fingerprint:
        return {"trained": False, "reason": "no_new_data", "pairs": len(pairs), "last_model": last["id"]}

    train = [(agg, label) for key, agg, label in pairs if not engagement.is_holdout(key)]
    holdout = [(agg, label) for key, agg, label in pairs if engagement.is_holdout(key)]
    weights, fit_info = engagement.fit(train)
    if weights is None:
        # Too little to learn from: nothing is trained, so nothing is recorded, and the
        # serving weights (the priors until a fit is deployed) stay.
        return {"trained": False, "reason": "too_few_pairs", "pairs": len(pairs), "train": len(train),
                "positives": fit_info["positives"]}

    # The fit is judged against the weights serving now, but only when a deployed registry
    # row stands behind them: weights the nightly pass wrote before the gate existed were
    # fit on every pair, the held-out ones included, so their held-out score would be
    # inflated and could keep rejecting honest fits. Against those, and against nothing,
    # the bar is the priors.
    validated = conn.execute("SELECT 1 FROM engagement_models WHERE status = 'deployed' LIMIT 1").fetchone()
    serving = _serving_weights(conn) if validated else dict(engagement.PRIORS)
    verdict = engagement.validate(weights, holdout, current=serving)
    status = "deployed" if verdict["accepted"] else "rejected"
    metrics = {"holdout": verdict["metrics"], "checks": verdict["checks"],
               "train": {"n": fit_info["n"], "positives": fit_info["positives"], "auc": fit_info["auc"]}}
    model_id = _record_model(conn, status=status, reason=verdict["reason"], n_train=len(train),
                             n_holdout=len(holdout), fingerprint=fingerprint, weights=weights,
                             metrics=metrics, now=now)
    if verdict["accepted"]:
        _deploy_weights(conn, weights, len(train), verdict["metrics"]["candidate"]["auc"], now)
    held = verdict["metrics"]
    result = {"trained": True, "model": model_id, "status": status, "reason": verdict["reason"],
              "train": len(train), "holdout": len(holdout),
              "auc": {name: held[name]["auc"] for name in ("candidate", "serving", "priors")},
              "log_loss": {name: held[name]["log_loss"] for name in ("candidate", "serving", "priors")}}
    log.info("engagement model %s: %s", status, json.dumps(result, default=str))
    return result


def models(conn, limit: int = MODELS_SHOWN) -> list[dict]:
    """The registry, newest first: what each fit scored and whether it was deployed."""
    rows = conn.execute(
        "SELECT id, trained_at, status, reason, n_train, n_holdout, metrics, git_commit"
        " FROM engagement_models ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
    out = []
    for r in rows:
        held = (r["metrics"] or {}).get("holdout") or {}
        out.append({"id": r["id"], "trained_at": r["trained_at"].isoformat(), "status": r["status"],
                    "reason": r["reason"], "train": r["n_train"], "holdout": r["n_holdout"],
                    "auc": {k: (held.get(k) or {}).get("auc") for k in ("candidate", "serving", "priors")},
                    "commit": r["git_commit"]})
    return out


def rollback(conn, model_id: int | None = None, now: datetime | None = None,
             pairs: list[tuple[str, dict, bool]] | None = None) -> dict:
    """Redeploy an earlier model: `model_id`, or else the deployed model before the one
    serving now, one further back each time it is run, and the priors when there is
    none. Rebuilds the totals under it and records the rollback as a registry row of its
    own (metrics.rollback_to), so the newest deployed row is always what serves. The row
    carries today's data fingerprint, so the next night retrains only on new data instead
    of at once redeploying what was just rolled back. `pairs` replaces the database's."""
    now = _now(now)
    deployed = conn.execute("SELECT id, weights, n_train, n_holdout, metrics FROM engagement_models"
                            " WHERE status = 'deployed' ORDER BY id DESC").fetchall()
    if model_id is not None:
        target = conn.execute("SELECT id, weights, n_train, n_holdout, metrics FROM engagement_models"
                              " WHERE id = %s", (model_id,)).fetchone()
        if target is None:
            raise ValueError(f"no engagement model {model_id}")
        if any(not isinstance(v, (int, float)) for v in (target["weights"] or {}).values()):
            raise ValueError(f"engagement model {model_id} has no usable weights (its fit diverged)")
    else:
        # What serves came from the newest deployed row, or, when that row is itself a
        # rollback, from the model it restored (None: the priors, nothing older to go to).
        source = None
        if deployed:
            meta = deployed[0]["metrics"] or {}
            source = meta["rollback_to"] if "rollback_to" in meta else deployed[0]["id"]
        older = [r for r in deployed if source is not None and r["id"] < source
                 and "rollback_to" not in (r["metrics"] or {})]
        target = older[0] if older else None
    weights = dict(target["weights"]) if target is not None else None
    reason = f"rollback to model {target['id']}" if target is not None else "rollback to the priors"
    _deploy_weights(conn, weights, target["n_train"] if target is not None else 0, None, now)
    model = _record_model(conn, status="deployed", reason=reason,
                          n_train=target["n_train"] if target is not None else 0,
                          n_holdout=target["n_holdout"] if target is not None else 0,
                          fingerprint=data_fingerprint(fit_pairs(conn) if pairs is None else pairs),
                          weights=weights or dict(engagement.PRIORS),
                          metrics={"rollback_to": target["id"] if target is not None else None}, now=now)
    rebuilt = rebuild(conn, now=now)
    log.info("engagement model %s", reason)
    return {"model": model, "reason": reason, "rebuild": rebuilt}


def offline(conn, now: datetime | None = None, *, force_retrain: bool = False) -> dict:
    """The nightly pass (compose one-shot `ranker`; k8s CronJob 07:55 UTC), the slow
    half of the offline/online split: everything a single click must not wait for.

    1. Retrain the engagement model when there is new data, and deploy the fit only if
       it passes the gate on held-out pairs (`retrain` above; the priors serve until a
       fit is deployed).
    2. Rebuild every user's totals under those weights (also repairs any drift from
       re-tagged events or failed in-transaction updates).
    3. Recompute the population tastes from the rebuilt totals: the prior new and
       thin users are ranked by. What people did, never what they stated: thirty
       students who tick "arts" in onboarding say nothing about what the campus saves.
    4. Learn which tags ride the same events (tag_similarity, the discount that
       keeps a synonym pair from scoring twice) and who shares whose tastes
       (user_neighbours, the "people with tastes like yours" part of a score), the
       latter over whole tastes, stated picks included, so a newcomer who only
       answered the questionnaire already has neighbours.

    The online half stays in the request path: record_change and record_batch move
    one user's totals in the same transaction as their write.
    """
    now = _now(now)
    # The fit's features are each pair's signals up to its decision (FIT_SQL), never
    # the re-reads that follow a save.
    model = retrain(conn, now, force=force_retrain)
    learned = conn.execute("SELECT count(*) AS n FROM signal_weights").fetchone()["n"] > 0

    rebuilt = rebuild(conn, now=now)

    stored = {uid: load_totals(conn, uid) for uid in sorted(_users_with_totals(conn, None))}
    pop = pecking.population_tastes(pecking.Tastes(totals) for totals in stored.values())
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

    profiles = {r["id"]: r["profile"] for r in conn.execute(PROFILES_SQL) if has_picks(r["profile"] or {})}
    whole: dict[int, pecking.Tastes] = {}
    for uid in sorted(set(stored) | set(profiles)):
        totals, profile = stored.get(uid) or pecking.Totals(), profiles.get(uid) or {}
        more, less = profile_bag(profile), profile_bag(profile, less=True)
        whole[uid] = pecking.Tastes(pecking.stated(totals, now, more, less) if (more or less) else totals)
    links = [(uid, other, s, now) for uid, others in pecking.neighbours(whole).items() for other, s in others]
    conn.execute("DELETE FROM user_neighbours")
    if links:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO user_neighbours (user_id, neighbour_id, similarity, as_of)"
                            " VALUES (%s, %s, %s, %s)", links)

    summary = {
        "commit": os.environ.get("GIT_COMMIT", "unknown"),
        "model": model,
        "weights": "learned" if learned else "priors",
        "rebuild": rebuilt,
        "population_tags": len(pop),
        "similar_pairs": len(pairs) // 2,
        "neighbour_links": len(links),
        "as_of": now.isoformat(),
    }
    log.info("offline pass: %s", json.dumps(summary, default=str))
    return summary


def show(conn, user_id: int, now: datetime | None = None) -> dict:
    """A user's tastes, strongest first, with the confidence behind each and the part of
    it their profile's picks account for (`stated`)."""
    state = taste_state(conn, user_id, now)
    tastes = state.tastes
    known = sorted(tastes.known().items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    return {
        "user_id": user_id,
        "mu": round(tastes.mu, 4),
        "sigma": round(tastes.sigma, 4),
        "tastes": [{"keyword": slug, "taste": round(a, 4), "confidence": round(tastes.evidence(slug)[1], 3),
                    "stated": round(state.stated_share(slug), 4)}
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
                      help="the nightly pass: retrain the engagement model (gated), rebuild, population tastes")
    what.add_argument("--models", action="store_true",
                      help="the engagement model registry, newest first: each fit, its held-out AUC, deployed or not")
    what.add_argument("--rollback", action="store_true",
                      help="redeploy the previous deployed engagement model (or --model N, or the priors)")
    parser.add_argument("--user", type=int, default=None, help="one user id; every user otherwise")
    parser.add_argument("--model", type=int, default=None, help="with --rollback: the registry id to redeploy")
    parser.add_argument("--force-retrain", action="store_true",
                        help="with --offline: retrain even when no pair changed since the last fit")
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
            result = offline(conn, force_retrain=args.force_retrain)
        elif args.models:
            result = {"models": models(conn)}
        elif args.rollback:
            result = rollback(conn, args.model)
        else:
            result = check(conn, args.user)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
