"""Implicit signals in the backend: the log, the per-pair aggregates, the totals.

The frontend batches what the user did short of an explicit action (POST /signals:
impressions, dwell milliseconds, panel opens, link follows, passes). Each batch is

    1. appended to `event_signals` (the raw log the engagement model is fit on),
    2. folded into `pair_signals` (one row of lifetime aggregates per user-event pair),
    3. turned into each touched pair's implicit pseudo-outcome: recommender/engagement.py
       maps the aggregates to a value in [-1, 1], and the user's totals get it through
       pecking.update_value, replacing the pair's previous implicit contribution. The
       totals are loaded and saved once per batch, not once per pair.

An explicit outcome (an RSVP, a like, a dislike) owns the pair: when one lands,
ranking.record_change calls retract_applied here and the implicit contribution leaves
the totals (the raw log keeps everything for the fit). If the explicit is later
withdrawn (a skip, an RSVP deleted), apply_implicit puts the engagement evidence back.

The dwell cap here is the last line of defence against a tab left open overnight: the
client pauses its clock on hidden tabs and idle users, and the engagement model's
dwell feature saturates anyway. `ms` on a single report is clamped, never trusted.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from recommender import engagement, pecking

from . import ranking

log = logging.getLogger(__name__)

KINDS = ("impression", "dwell", "detail", "link", "pass")
SURFACES = ("flit", "discover", "multiday", "panel", "list")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def record_batch(conn, user_id: int, signals: list[dict], now: datetime | None = None,
                 apply: bool = True) -> dict:
    """One flushed batch from the client. Unknown event ids are skipped, not an error:
    the feed may have changed under the client. Returns a small summary for the log.
    With `apply=False` only the log and aggregates are written; the caller moves the
    totals itself (the route does it inside a savepoint, so a totals bug can never
    lose the log)."""
    now = _now(now)
    ids = sorted({int(s["event_id"]) for s in signals})
    known = {r["id"] for r in conn.execute("SELECT id FROM events WHERE id = ANY(%s)", (ids,))}
    rows, pairs = [], {}
    for s in signals:
        event_id, kind = int(s["event_id"]), s["kind"]
        if event_id not in known or kind not in KINDS:
            continue
        ms = min(int(s.get("ms") or 0), engagement.DWELL_SIGNAL_CAP_MS) if kind == "dwell" else None
        position = s.get("position")
        rows.append((user_id, event_id, kind, ms, s.get("surface", "list"), position, now))
        agg = pairs.setdefault(event_id, {"impressions": 0, "dwell_ms": 0, "details": 0,
                                          "links": 0, "passes": 0, "rank_sum": 0, "rank_n": 0})
        key = {"impression": "impressions", "dwell": "dwell_ms", "detail": "details",
               "link": "links", "pass": "passes"}[kind]
        agg[key] += ms if kind == "dwell" else 1
        if position is not None and kind in ("impression", "dwell"):
            agg["rank_sum"] += int(position)
            agg["rank_n"] += 1

    if rows:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO event_signals (user_id, event_id, kind, ms, surface, position, created_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)", rows)
        for event_id, agg in pairs.items():
            conn.execute(
                """
                INSERT INTO pair_signals (user_id, event_id, impressions, dwell_ms, details, links,
                                          passes, rank_sum, rank_n, first_at, last_at)
                VALUES (%(u)s, %(e)s, %(imp)s, %(dw)s, %(de)s, %(li)s, %(pa)s, %(rs)s, %(rn)s, %(now)s, %(now)s)
                ON CONFLICT (user_id, event_id) DO UPDATE SET
                    impressions = pair_signals.impressions + EXCLUDED.impressions,
                    dwell_ms = LEAST(pair_signals.dwell_ms + EXCLUDED.dwell_ms, %(cap)s),
                    details = pair_signals.details + EXCLUDED.details,
                    links = pair_signals.links + EXCLUDED.links,
                    passes = pair_signals.passes + EXCLUDED.passes,
                    rank_sum = pair_signals.rank_sum + EXCLUDED.rank_sum,
                    rank_n = pair_signals.rank_n + EXCLUDED.rank_n,
                    last_at = EXCLUDED.last_at
                """,
                {"u": user_id, "e": event_id, "now": now, "cap": engagement.DWELL_PAIR_CAP_MS,
                 "imp": agg["impressions"], "dw": agg["dwell_ms"], "de": agg["details"],
                 "li": agg["links"], "pa": agg["passes"], "rs": agg["rank_sum"], "rn": agg["rank_n"]},
            )
        if apply:
            apply_pairs(conn, user_id, list(pairs), now)
    return {"recorded": len(rows), "skipped": len(signals) - len(rows), "pair_ids": list(pairs)}


def load_weights(conn) -> dict[str, float]:
    """The engagement model's weights: the hand-set priors, overlaid with whatever the
    offline pass has learned. An empty table means the priors are the model."""
    weights = dict(engagement.PRIORS)
    for row in conn.execute("SELECT feature, weight FROM signal_weights"):
        weights[row["feature"]] = row["weight"]
    return weights


def aggregates_of(row: dict) -> dict:
    """A pair_signals row as the engagement model reads it."""
    return {
        "impressions": row["impressions"], "dwell_ms": row["dwell_ms"], "details": row["details"],
        "links": row["links"], "passes": row["passes"],
        "rank": row["rank_sum"] / row["rank_n"] if row["rank_n"] else None,
    }


def _applied(row: dict) -> tuple[float, datetime, float] | None:
    if row["applied_at"] is None:
        return None
    return row["applied_value"], row["applied_at"], row["applied_confidence"]


def apply_pairs(conn, user_id: int, event_ids: list[int], now: datetime | None = None) -> bool:
    """Bring these pairs' implicit contributions in the totals up to date with their
    aggregates, each new estimate replacing the old one. A pair an explicit outcome
    owns gets nothing (and loses anything it still had). One totals round trip."""
    rows = conn.execute("SELECT * FROM pair_signals WHERE user_id = %s AND event_id = ANY(%s)",
                        (user_id, event_ids)).fetchall()
    if not rows:
        return False
    now = _now(now)
    weights = load_weights(conn)
    totals = ranking.load_totals(conn, user_id, lock=True)
    bags = ranking.event_bags(conn, [r["event_id"] for r in rows])
    updates, moved = [], False
    for row in rows:
        event_id = row["event_id"]
        previous = _applied(row)
        bag = bags.get(event_id, [])
        if ranking.current_outcome(conn, user_id, event_id) is not None:
            if previous is not None:
                pecking.retract_value(totals, previous, now, bag)
                updates.append((None, None, None, user_id, event_id))
                moved = True
            continue
        value, confidence = engagement.implicit(aggregates_of(row), weights)
        if confidence == 0.0:
            if previous is not None:
                pecking.retract_value(totals, previous, now, bag)
                updates.append((None, None, None, user_id, event_id))
                moved = True
            continue
        pecking.update_value(totals, value, row["last_at"], bag, confidence, previous=previous)
        updates.append((value, confidence, row["last_at"], user_id, event_id))
        moved = True
    if moved:
        ranking.save_totals(conn, user_id, totals)
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE pair_signals SET applied_value = %s, applied_confidence = %s, applied_at = %s"
                " WHERE user_id = %s AND event_id = %s", updates)
    return moved


def apply_implicit(conn, user_id: int, event_id: int, now: datetime | None = None) -> bool:
    """One pair's implicit contribution brought up to date (used when an explicit
    outcome is withdrawn and the engagement evidence should speak again)."""
    return apply_pairs(conn, user_id, [event_id], now)


def retract_applied(conn, user_id: int, event_id: int, now: datetime | None = None) -> bool:
    """Take the pair's implicit contribution out of the totals (an explicit outcome now
    owns the pair). The raw log and the aggregates stay: they are training data.
    apply_pairs does the right thing either way; the name says why it is called."""
    return apply_pairs(conn, user_id, [event_id], now)
