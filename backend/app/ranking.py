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
as pseudo-outcomes (app/signals.py); rebuild and check cover both.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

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
# The flat bag: keywords and taxonomy slugs together (see the module docstring).
BAG_SQL = """
SELECT keyword_slug AS slug FROM event_keywords WHERE event_id = %(event_id)s
UNION
SELECT tag_slug FROM event_effective_tags WHERE event_id = %(event_id)s
ORDER BY slug
"""
BAGS_SQL = """
SELECT event_id, keyword_slug AS slug FROM event_keywords WHERE event_id = ANY(%(ids)s)
UNION
SELECT event_id, tag_slug FROM event_effective_tags WHERE event_id = ANY(%(ids)s)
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
    """The same, from a feed row (`keywords_json` and `tags_json`, db.CARD_TAGS_JOIN)."""
    keywords = list(row.get("keywords_json") or [])
    slugs = [t["slug"] for t in (row.get("tags_json") or [])]
    return sorted(set(keywords) | set(slugs))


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
    """The crowd's mean score over each category's rows: how the crowd rates the
    category itself, which the spread turns into its share. (The best row's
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


def ranked(conn, user_id: int, rows: list[dict], now: datetime | None = None) -> list[dict]:
    """The feed rows in Pecking Order, with the exploration pass on top: while a
    user has little evidence, categories are spread through the top of the list
    (pecking.diversify) so their first sessions show the breadth of what exists
    and their clicks teach the ranker faster; it fades out by ~10 outcomes. A
    user with no tastes and no population to borrow from gets the soonest-first
    rows, still spread."""
    totals = load_totals(conn, user_id)
    now = _now(now)
    if totals.as_of is not None and now > totals.as_of:
        pecking.decay(totals, now)
    tastes = pecking.Tastes(totals, population=population(conn))
    reasons: dict[int, str] = {}
    if tastes.known() or tastes.population:
        events = [{"id": r["id"], "start_time": r["start_time"], "tags": bag_of_row(r), "row": r} for r in rows]
        ordered = [e["row"] for e in pecking.rank(events, tastes)]
        # Why each event is where it is, for the card's provenance mark: scored up by
        # the user's own history (for-you), or by the crowd's (popular). The noise
        # cut mirrors scoring, so a mark never appears on a taste too small to rank.
        tau = pecking.DEFAULT.tau
        for e in events:
            if pecking.score(e["tags"], tastes) > 0:
                personal = any(tastes.evidence(t)[1] > 0 and abs(tastes(t)) >= tau for t in e["tags"])
                reasons[e["id"]] = "for-you" if personal else "popular"
    else:
        ordered = rows
    before = {row["id"]: i for i, row in enumerate(ordered)}
    # The crowd's score for every row, once: what the spread, the crowd-pick slot
    # and the provenance mark read.
    crowd_scores: dict[int, float] = {}
    if tastes.population:
        crowd_tastes = pecking.Tastes(pecking.Totals(), population=tastes.population)
        crowd_scores = {r["id"]: pecking.score(bag_of_row(r), crowd_tastes) for r in ordered}
    strength = pecking.explore_strength(totals)
    if strength >= 1.0:
        # No evidence at all: slots go to categories by the crowd's typical score
        # for the category's events (equal shares when there is no crowd table
        # yet). The spread IS this feed's exploration: every category keeps a
        # floor share, so the newcomer slot below would only duplicate it and
        # hide how the shares move as the crowd's table moves.
        typical = _typical_by_category(ordered, crowd_scores) if crowd_scores else {}
        ordered = pecking.spread(ordered, _category_of_row, weight=(lambda c: typical.get(c, 0.0)) if typical else None)
    else:
        ordered = pecking.diversify(ordered, _category_of_row, strength)
        # And every fifth card near the top is a newcomer, alternating a category
        # the ranker knows least about with the crowd's best remaining pick: the
        # way a changed taste, or a campus-wide shift the user has no evidence
        # for yet, gets on screen.
        crowd = (lambda row: crowd_scores.get(row["id"], 0.0)) if crowd_scores else None  # noqa: E731
        known = lambda category: tastes.familiarity(category, now)  # noqa: E731  evidence, faded by its age
        ordered = pecking.explore_slots(ordered, _category_of_row, crowd=crowd, known=known)
    for i, row in enumerate(ordered):
        reason = reasons.get(row["id"])
        # Explore marks diversify's own picks: a category-carrying card pulled up
        # for variety. A card that merely drifted up when others were delayed (no
        # facet, so never actively chosen) carries no mark.
        if reason is None and before[row["id"]] - i >= 2 and _category_of_row(row) is not None:
            reason = "explore"
        row["reason"] = reason
    return ordered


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


def value_history(conn, user_id: int | None = None, weights: dict | None = None):
    """Everything the totals are made of, {user_id: [(value, when, confidence, bag)]}:
    the explicit outcomes (latest action per pair, confidence 1) and, for pairs no
    explicit outcome owns, the implicit pseudo-outcome from the pair's aggregates
    under the current engagement weights. Also returns, for every pair with
    signals, what its applied_* columns should say ({(user, event): (v, conf, at)
    or None}), so a rebuild can leave them in sync."""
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

    The online half stays in the request path: record_change and record_batch move
    one user's totals in the same transaction as their write.
    """
    from . import signals  # late: signals imports this module

    now = _now(now)
    rows = conn.execute(IMPLICIT_SQL, {"user_id": None}).fetchall()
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
    pop = pecking.population_tastes(pecking.Tastes(load_totals(conn, uid)) for uid in users)
    conn.execute("DELETE FROM population_tastes")
    if pop:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO population_tastes (tag_slug, taste, as_of) VALUES (%s, %s, %s)",
                            [(slug, taste, now) for slug, taste in pop.items()])

    summary = {
        "commit": os.environ.get("GIT_COMMIT", "unknown"),
        "engagement_fit": fit_info,
        "weights": "learned" if weights is not None else "priors",
        "rebuild": rebuilt,
        "population_tags": len(pop),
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
