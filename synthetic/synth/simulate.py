"""The simulation loop: days of sessions, five ranking policies, the real code.

Policies, compared on the identical population (same taste trajectories, same
session schedule, same per-(user, event, day) reaction dice):

    random         shuffled feed: the floor
    chronological  soonest-first: what the app ships today
    population     everyone gets the crowd's ranking: the best UNIFORM treatment,
                   the baseline personalization must beat for the heterogeneity
                   to count as actionable (1.205's test)
    personalized   the full system: per-user totals moved by explicit outcomes
                   and engagement-derived implicit values, population prior,
                   nightly offline pass
    oracle         ranked by true expected affinity: the ceiling

`History` is the pair-state machine the backend implements against Postgres,
kept here in-process so the simulation exercises the identical arithmetic:
one state per (user, event) in {none, implicit, explicit}; implicit values are
recomputed from the pair's lifetime aggregates and REPLACE the previous implicit
entry; an explicit outcome retracts the implicit and supersedes it for good
(later signals are still logged for the fit, but never re-enter the totals).

The offline/online split, demonstrated: per-reaction updates touch one user's
totals (online); each night the population tastes are recomputed from everyone's
totals, and twice a week the engagement weights are refit from the accumulated
(aggregates, converted?) pairs — shrinking toward the hand-set priors — and the
new weights apply to implicit values from then on (offline).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from recommender import engagement, pecking

from . import behave
from .events import Event, corpus
from .seeds import rng as seeded
from .users import SHIFT_FRACTION, SynthUser, affinity, population

POLICIES = ("random", "chronological", "population", "personalized", "oracle")
# Policies that maintain totals: the two whose rankings read them. The other
# three need none, which is faithful — a shuffle has no model to update.
LEARNING = {"population", "personalized"}
FIT_EVERY_DAYS = 4          # the offline pass refits twice a week
FIT_SAMPLE = 1500           # pairs per refit; keeps the pure-python fit quick
FIT_ITERS = 250

# The "refit rescue" scenario's deliberately miscalibrated engagement priors:
# the naive "all engagement is interest" mistake a first draft would ship.
# Dwell is overweighted, an active dismissal reads as fascination (a pass IS
# engagement, naively), and being shown again and again without a touch counts
# for nothing. bias, detail, link and rank keep their shipped values, so the
# error is believable, not a strawman. The scenario exists to show the offline
# refit CORRECTING a wrong ladder from real outcomes; the shipped priors stay
# what they are.
NAIVE_PRIORS: dict[str, float] = {
    "bias": -1.4, "dwell": 2.8, "detail": 1.3, "link": 2.0,
    "pass_": 1.2, "seen_unmoved": 0.0, "rank": -0.35,
}


@dataclass
class Pair:
    """One (user, event): lifetime aggregates plus what the totals carry for it."""
    aggs: dict = field(default_factory=lambda: {
        "impressions": 0, "dwell_ms": 0, "details": 0, "links": 0, "passes": 0})
    rank_sum: int = 0
    implicit: tuple[float, datetime, float] | None = None
    explicit: tuple[str, datetime] | None = None


class History:
    """One user's pair states and totals: the backend's write path, in memory."""

    def __init__(self, weights_ref: dict):
        self.totals = pecking.Totals()
        self.pairs: dict[int, Pair] = {}
        self.weights_ref = weights_ref  # {"w": dict | None}; None means the priors

    def _agg(self, pair: Pair) -> dict:
        agg = dict(pair.aggs)
        if pair.aggs["impressions"]:
            agg["rank"] = pair.rank_sum / pair.aggs["impressions"]
        return agg

    def see(self, event: Event, at: datetime, position: int, reaction: behave.Reaction) -> None:
        pair = self.pairs.setdefault(event.id, Pair())
        pair.aggs["impressions"] += 1
        pair.rank_sum += position
        # The server believes a single dwell report only up to its cap: a card
        # abandoned on screen arrives huge and leaves modest.
        pair.aggs["dwell_ms"] += min(reaction.dwell_ms, engagement.DWELL_SIGNAL_CAP_MS)
        pair.aggs["details"] += int(reaction.detail)
        pair.aggs["links"] += int(reaction.link)
        pair.aggs["passes"] += int(reaction.passed)
        if reaction.explicit:
            self._act(pair, event, reaction.explicit, at)
        elif pair.explicit is None:
            value, confidence = engagement.implicit(self._agg(pair), self.weights_ref["w"])
            pecking.update_value(self.totals, value, at, event.bag,
                                 confidence=confidence, previous=pair.implicit)
            pair.implicit = (value, at, confidence)

    def _act(self, pair: Pair, event: Event, outcome: str, at: datetime) -> None:
        if pair.implicit is not None:
            pecking.retract_value(self.totals, pair.implicit, at, event.bag)
            pair.implicit = None
        pecking.update(self.totals, outcome, at, event.bag, previous=pair.explicit)
        pair.explicit = (outcome, at)

    def tastes(self, now: datetime, pop: dict[str, float] | None) -> pecking.Tastes:
        if self.totals.as_of is not None and now > self.totals.as_of:
            pecking.decay(self.totals, now)
        return pecking.Tastes(self.totals, population=pop)

    def fit_rows(self):
        """(aggregates, ended in an explicit positive) per shown pair, for the fit."""
        for pair in self.pairs.values():
            if pair.aggs["impressions"] or pair.aggs["dwell_ms"]:
                label = pair.explicit is not None and pair.explicit[0] in ("going", "interested")
                yield self._agg(pair), label

    def reweight(self, events: dict[int, Event]) -> None:
        """What the backend's nightly rebuild does after a weight refit: every
        pair still owned by its implicit entry gets that entry recomputed under
        the CURRENT weights, replacing the old one in the totals (same
        timestamp, so decay is untouched). Without this, values computed under
        superseded weights would linger until the pair was next touched."""
        for eid, pair in self.pairs.items():
            if pair.explicit is None and pair.implicit is not None:
                at = pair.implicit[1]
                value, confidence = engagement.implicit(self._agg(pair), self.weights_ref["w"])
                pecking.update_value(self.totals, value, at, events[eid].bag,
                                     confidence=confidence, previous=pair.implicit)
                pair.implicit = (value, at, confidence)

    def rebuild(self, now: datetime, events: dict[int, Event]) -> pecking.Totals:
        """The --check invariant: the totals, recomputed from the pair states."""
        rows = []
        for eid, pair in self.pairs.items():
            if pair.explicit is not None:
                rows.append((pecking.LADDER[pair.explicit[0]], pair.explicit[1], 1.0, events[eid].bag))
            elif pair.implicit is not None:
                v, at, c = pair.implicit
                rows.append((v, at, c, events[eid].bag))
        return pecking.rebuild_values(rows, now)

    def disliked(self, eid: int) -> bool:
        pair = self.pairs.get(eid)
        return pair is not None and pair.explicit is not None and pair.explicit[0] == "disliked"


def _rank(policy: str, user: SynthUser, upcoming: list[Event], day: int, now: datetime,
          history: History | None, pop: dict[str, float], seed: int) -> list[Event]:
    if policy == "random":
        order = list(upcoming)
        seeded(seed, "shuffle", user.id, day).shuffle(order)
        return order
    if policy == "chronological":
        return sorted(upcoming, key=lambda e: (e.start, e.id))
    if policy == "oracle":
        return sorted(upcoming, key=lambda e: (-affinity(user, e, day, seed, systematic_only=True),
                                               e.start, e.id))
    if policy == "population":
        tastes = pecking.Tastes(pecking.Totals(), population=pop)
    else:
        tastes = history.tastes(now, pop)
    by_id = {e.id: e for e in upcoming}
    ranked = pecking.rank([e.as_rankable() for e in upcoming], tastes)
    return [by_id[r["id"]] for r in ranked]


def run(users_n: int = 60, events_n: int = 400, days: int = 14, seed: int = 7, *,
        shift: bool = True, refit: bool = True,
        engagement_priors: dict[str, float] | None = None,
        fit_shrink_pairs: float | None = None,
        policies: tuple[str, ...] = POLICIES) -> dict:
    """Simulate the chosen policies over the same population; return raw results.

    Scenario knobs: `shift=False` runs the identical population with no mid-sim
    interest shift (the clean learning story); `refit=False` keeps the starting
    weights for the whole run (the refit-neutrality check); `engagement_priors`
    starts the personalized policy from a different ladder (the refit-rescue
    scenario starts it from NAIVE_PRIORS) and is also what the refit shrinks
    toward  the system believes its priors, wrong or not. `fit_shrink_pairs`
    overrides engagement.fit's prior pull for that scenario.
    """
    t0 = datetime(2026, 11, 2, tzinfo=timezone.utc)
    events = corpus(events_n, days, seed, t0=t0)
    by_id = {e.id: e for e in events}
    people = population(users_n, days, seed,
                        shift_fraction=SHIFT_FRACTION if shift else 0.0)
    shifted = [u for u in people if u.shift_day is not None]
    exposure_policies = [p for p in ("personalized", "population", "oracle") if p in policies]

    out: dict = {
        "config": {"users": users_n, "events": events_n, "days": days, "seed": seed,
                   "shift": shift, "refit": refit, "policies": list(policies),
                   "priors": "naive" if engagement_priors else "shipped"},
        "policies": {p: {"hit10": [], "engagement": [], "pairwise": [], "cum_positives": [],
                         "top10_slots": []} for p in policies},
        "adaptation": {"shift_day": shifted[0].shift_day if shifted else None,
                       "shifted_users": len(shifted),
                       "exposure": {p: [] for p in exposure_policies}},
        "fit": {},
        # The offline cadence, for the chart's markers: population tastes are
        # recomputed every night; the weight refits are listed as they happen.
        "offline": {"population_recompute": "nightly", "fit_every_days": FIT_EVERY_DAYS,
                    "refits": []},
    }

    for policy in policies:
        weights_ref = {"w": dict(engagement_priors) if engagement_priors else None}
        histories = {u.id: History(weights_ref) for u in people} if policy in LEARNING else {}
        pop_tastes: dict[str, float] = {}
        fit_log: list[dict] = []
        cum_positives = 0

        for day in range(days):
            day_hits = day_top10 = day_pos = day_imp = 0
            day_pairs_right = day_pairs = 0
            exposure_hits = exposure_slots = 0

            for user in people:
                # The schedule is policy-independent: same sessions, same surface,
                # same appetite, whichever ranking is being judged.
                sched = seeded(seed, "sched", user.id, day)
                if sched.random() >= user.traits["sessions_per_week"] / 7.0:
                    continue
                surface = "deck" if sched.random() < user.traits["flit_pref"] else "discover"
                budget = user.traits["cards_per_session"]
                leave_open = sched.random() < user.traits["leave_open_prob"]
                now = t0 + timedelta(days=day, hours=12)

                history = histories.get(user.id)
                upcoming = [e for e in events if e.start >= now
                            and not (history and history.disliked(e.id))]
                ranked = _rank(policy, user, upcoming, day, now, history, pop_tastes, seed)

                # Adaptation telemetry: how much of the top-10 the ranker gives
                # to a shifted user's NEW topic (measured on what was RANKED,
                # not what happened to be seen, so it isolates the policy).
                if policy in exposure_policies and user.new_topic and day >= user.shift_day:
                    top = ranked[:10]
                    exposure_slots += len(top)
                    exposure_hits += sum(1 for e in top if e.topic == user.new_topic)

                seen_count = 0
                seen_cards: list[tuple[int, Event, behave.Reaction]] = []
                for position, event in enumerate(ranked):
                    if seen_count >= budget:
                        break
                    rng = seeded(seed, "react", user.id, event.id, day)
                    if not behave.sees(rng, surface, position):
                        continue
                    seen_count += 1
                    a = affinity(user, event, day, seed)
                    reaction = behave.react(rng, a, user.traits, surface)
                    if leave_open and seen_count == budget:
                        reaction.dwell_ms = behave.left_open_dwell_ms(rng)
                    seen_cards.append((position, event, reaction))
                    if history:
                        history.see(event, now, position, reaction)

                    day_imp += 1
                    positive = reaction.explicit in ("going", "interested")
                    day_pos += int(positive)
                    cum_positives += int(positive)
                    if position < 10:
                        day_top10 += 1
                        day_hits += int(positive)

                # Pairwise accuracy: among this session's explicit outcomes, how
                # often did the ranking put a yes above a no?
                pos_ranks = [p for p, _, r in seen_cards if r.explicit in ("going", "interested")]
                neg_ranks = [p for p, _, r in seen_cards if r.explicit == "disliked"]
                for pr in pos_ranks:
                    for nr in neg_ranks:
                        day_pairs += 1
                        day_pairs_right += int(pr < nr)

            # The nightly offline pass (only meaningful where totals exist).
            if policy in LEARNING:
                all_tastes = (histories[u.id].tastes(t0 + timedelta(days=day + 1), None)
                              for u in people)
                pop_tastes = pecking.population_tastes(all_tastes)
                if policy == "personalized" and refit and day and day % FIT_EVERY_DAYS == 0:
                    rows = [row for u in people for row in histories[u.id].fit_rows()]
                    sample = seeded(seed, "fit", day).sample(rows, min(len(rows), FIT_SAMPLE))
                    start = engagement_priors or engagement.PRIORS
                    fitted, info = engagement.fit(
                        sample, priors=start, iters=FIT_ITERS,
                        **({"shrink_pairs": fit_shrink_pairs} if fit_shrink_pairs else {}))
                    out["offline"]["refits"].append(
                        {"day": day, "learned": fitted is not None, "n": info.get("n")})
                    if fitted is not None:
                        from .metrics import weights_auc  # no cycle: metrics is leaf
                        weights_ref["w"] = fitted
                        info["day"] = day
                        info["prior_auc"] = round(weights_auc(sample, start) or 0.0, 4)
                        out["fit"] = {"weights": fitted, "info": info, "priors": dict(start)}
                        # The backend's nightly rebuild recomputes every pair's
                        # implicit value under the new weights; mirror it.
                        for u in people:
                            histories[u.id].reweight(by_id)

            m = out["policies"][policy]
            m["hit10"].append(day_hits / day_top10 if day_top10 else None)
            m["engagement"].append(day_pos / day_imp if day_imp else None)
            m["pairwise"].append(day_pairs_right / day_pairs if day_pairs else None)
            m["cum_positives"].append(cum_positives)
            m["top10_slots"].append(day_top10)
            if policy in exposure_policies:
                out["adaptation"]["exposure"][policy].append(
                    exposure_hits / exposure_slots if exposure_slots else None)

        if policy == "personalized":
            # The --check invariant, in-process: incremental totals == rebuild.
            now = t0 + timedelta(days=days)
            worst = 0.0
            for u in people[:10]:
                live = histories[u.id].totals
                if live.as_of is not None and now > live.as_of:
                    pecking.decay(live, now)
                rebuilt = histories[u.id].rebuild(now, by_id)
                worst = max(worst, abs(live.W - rebuilt.W), abs(live.R - rebuilt.R))
                for slug in set(live.tags) | set(rebuilt.tags):
                    worst = max(worst,
                                abs(live.tags.get(slug, pecking.TagTotals()).D
                                    - rebuilt.tags.get(slug, pecking.TagTotals()).D))
            out["rebuild_max_difference"] = worst

    out["adaptation"].update(_days_to_adapt(out["adaptation"]))
    return out


def _days_to_adapt(adaptation: dict) -> dict:
    """Two milestones after the shift, in days: `surfaced` — the new topic holds
    at least 5% of the personalized top-10 (the ranker has noticed at all); and
    `matched` — it gives the new topic as much of the top-10 as the uniform
    crowd ranking does. The gap between the two is the exploration problem:
    a ranker that only learns from what it already shows is slow to discover
    a taste it has no reason to serve (DESIGN.md lists an exploration slot as
    future work; this measures why it is needed)."""
    shift_day = adaptation["shift_day"]
    exposure = adaptation["exposure"]
    if shift_day is None or "personalized" not in exposure or "population" not in exposure:
        return {"surfaced": None, "matched": None}
    pers, pop = exposure["personalized"], exposure["population"]
    surfaced = matched = None
    for i, (a, b) in enumerate(zip(pers, pop)):
        if a is None:
            continue
        if surfaced is None and a >= 0.05:
            surfaced = max(0, i - shift_day)
        if matched is None and b is not None and a >= b - 0.02:
            matched = max(0, i - shift_day)
    return {"surfaced": surfaced, "matched": matched}
