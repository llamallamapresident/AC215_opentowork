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
    python -m app.ranking --show --user N        one user's keyword tastes, strongest first

Vocabulary: the classifier's keywords (event_keywords) and nothing else. The taxonomy
tags are a separate, user-facing set and stay out of the ranking by decision
(2026-10-29), so a database the classifier has not run on ranks soonest-first.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from datetime import datetime, timezone

from recommender import pecking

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
BAG_SQL = "SELECT keyword_slug FROM event_keywords WHERE event_id = %(event_id)s ORDER BY keyword_slug"
BAGS_SQL = "SELECT event_id, keyword_slug FROM event_keywords WHERE event_id = ANY(%(ids)s)"


def _resolve(row: dict) -> tuple[str, datetime] | None:
    return pecking.resolve(row["rsvp_status"], row["rsvp_at"], row["interaction"], row["interaction_at"])


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def current_outcome(conn, user_id: int, event_id: int) -> tuple[str, datetime] | None:
    """(outcome, when) for this pair from the rows as they stand, or None for no signal."""
    return _resolve(conn.execute(OUTCOME_SQL, {"user_id": user_id, "event_id": event_id}).fetchone())


def event_bag(conn, event_id: int) -> list[str]:
    """The event's keywords, the tags Pecking Order scores on."""
    return [r["keyword_slug"] for r in conn.execute(BAG_SQL, {"event_id": event_id})]


def bag_of_row(row: dict) -> list[str]:
    """The same, from a feed row (`keywords_json`, assembled by db.CARD_TAGS_JOIN)."""
    return list(row.get("keywords_json") or [])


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
    head = conn.execute("SELECT w, r, q, as_of FROM user_stats WHERE user_id = %s" + (" FOR UPDATE" if lock else ""),
                        (user_id,)).fetchone()
    if head is None:
        return pecking.Totals()
    totals = pecking.Totals(as_of=head["as_of"], W=head["w"], R=head["r"], Q=head["q"])
    for row in conn.execute("SELECT tag_slug, d, r FROM user_tag_stats WHERE user_id = %s", (user_id,)):
        totals.tags[row["tag_slug"]] = pecking.TagTotals(D=row["d"], R=row["r"])
    return totals


def save_totals(conn, user_id: int, totals: pecking.Totals, *, replace: bool = False) -> None:
    """Write the totals back. `replace` drops the tag rows the totals no longer have (a rebuild)."""
    if totals.as_of is None:
        totals.as_of = _now(None)
    conn.execute(
        """
        INSERT INTO user_stats (user_id, w, r, q, as_of) VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (user_id) DO UPDATE SET w = EXCLUDED.w, r = EXCLUDED.r, q = EXCLUDED.q, as_of = EXCLUDED.as_of
        """,
        (user_id, totals.W, totals.R, totals.Q, totals.as_of),
    )
    if replace:
        conn.execute("DELETE FROM user_tag_stats WHERE user_id = %s", (user_id,))
    if totals.tags:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO user_tag_stats (user_id, tag_slug, d, r) VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id, tag_slug) DO UPDATE SET d = EXCLUDED.d, r = EXCLUDED.r
                """,
                [(user_id, slug, tt.D, tt.R) for slug, tt in totals.tags.items()],
            )


def record_change(conn, user_id: int, event_id: int, before: tuple[str, datetime] | None,
                  now: datetime | None = None) -> bool:
    """Move the user's totals after a write to interactions or rsvps for this event.

    Call it inside the same transaction as the write, with `before` taken by
    `current_outcome` before the write. A pair that ends with no signal (an RSVP
    deleted, the heart taken back) has its old contribution retracted. Returns
    whether anything moved.
    """
    after = current_outcome(conn, user_id, event_id)
    if after == before:
        return False
    totals = load_totals(conn, user_id, lock=True)
    bag = event_bag(conn, event_id)
    if after is None:
        pecking.retract(totals, before, _now(now), bag)
    else:
        pecking.update(totals, after[0], after[1], bag, previous=before)
    save_totals(conn, user_id, totals)
    return True


# -- the ranked feed -------------------------------------------------------------------------

def tastes_for(conn, user_id: int, now: datetime | None = None) -> pecking.Tastes:
    """The user's tastes right now, from the stored totals decayed to the moment."""
    totals = load_totals(conn, user_id)
    now = _now(now)
    if totals.as_of is not None and now > totals.as_of:
        pecking.decay(totals, now)
    return pecking.Tastes(totals)


def ranked(conn, user_id: int, rows: list[dict], now: datetime | None = None) -> list[dict]:
    """The feed rows in Pecking Order. A user with no tastes gets the rows unchanged,
    which is soonest first (db.feed_rows orders by start time)."""
    tastes = tastes_for(conn, user_id, now)
    if not tastes.known():
        return rows
    events = [{"id": r["id"], "start_time": r["start_time"], "tags": bag_of_row(r), "row": r} for r in rows]
    return [e["row"] for e in pecking.rank(events, tastes)]


# -- rebuild and check -----------------------------------------------------------------------

def history(conn, user_id: int | None = None) -> dict[int, list[tuple[str, datetime, list[str]]]]:
    """Every outcome in the history tables, {user_id: [(outcome, when, keywords), ...]},
    one per (user, event) pair, the latest action only."""
    rows = conn.execute(HISTORY_SQL, {"user_id": user_id}).fetchall()
    bags: dict[int, list[str]] = defaultdict(list)
    ids = sorted({r["event_id"] for r in rows})
    if ids:
        for b in conn.execute(BAGS_SQL, {"ids": ids}):
            bags[b["event_id"]].append(b["keyword_slug"])
    out: dict[int, list] = defaultdict(list)
    for r in rows:
        outcome = _resolve(r)
        if outcome is not None:
            out[r["user_id"]].append((outcome[0], outcome[1], bags.get(r["event_id"], [])))
    return out


def _users_with_totals(conn, user_id: int | None) -> set[int]:
    sql = "SELECT user_id FROM user_stats" + (" WHERE user_id = %(user_id)s" if user_id is not None else "")
    return {r["user_id"] for r in conn.execute(sql, {"user_id": user_id})}


def rebuild(conn, user_id: int | None = None, now: datetime | None = None) -> dict:
    """Recompute and store the totals from the history, for one user or for everyone.
    A user who has totals but no outcomes left gets empty ones."""
    now = _now(now)
    outcomes = history(conn, user_id)
    targets = set(outcomes) | _users_with_totals(conn, user_id) | ({user_id} if user_id is not None else set())
    for uid in sorted(targets):
        save_totals(conn, uid, pecking.rebuild(outcomes.get(uid, []), now), replace=True)
    log.info("rebuilt totals for %d user(s) from %d outcome(s)", len(targets), sum(map(len, outcomes.values())))
    return {"users": len(targets), "outcomes": sum(map(len, outcomes.values())), "as_of": now.isoformat()}


def _difference(a: pecking.Totals, b: pecking.Totals) -> float:
    diffs = [abs(a.W - b.W), abs(a.R - b.R), abs(a.Q - b.Q)]
    for slug in set(a.tags) | set(b.tags):
        ta, tb = a.tags.get(slug, pecking.TagTotals()), b.tags.get(slug, pecking.TagTotals())
        diffs += [abs(ta.D - tb.D), abs(ta.R - tb.R)]
    return max(diffs)


def check(conn, user_id: int | None = None, now: datetime | None = None, tolerance: float = 1e-6) -> dict:
    """Compare the stored totals with a fresh rebuild, user by user, writing nothing.
    The design's own test (DESIGN.md 2.10), run against the real database."""
    now = _now(now)
    outcomes = history(conn, user_id)
    targets = set(outcomes) | _users_with_totals(conn, user_id)
    worst, worst_user = 0.0, None
    for uid in sorted(targets):
        stored = load_totals(conn, uid)
        if stored.as_of is not None and now > stored.as_of:
            pecking.decay(stored, now)
        diff = _difference(stored, pecking.rebuild(outcomes.get(uid, []), now))
        if diff > worst:
            worst, worst_user = diff, uid
    return {"users": len(targets), "max_difference": worst, "worst_user": worst_user, "ok": worst <= tolerance}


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
        else:
            result = check(conn, args.user)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
