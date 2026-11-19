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
    static         (opt-in via `policies`) everyone ranked by a FIXED crowd
                   table that is never recomputed: the wrong-beliefs scenario's
                   ranking that never checks itself

`History` is the pair-state machine the backend implements against Postgres,
kept here in-process so the simulation exercises the identical arithmetic:
one state per (user, event) in {none, implicit, explicit}; implicit values are
recomputed from the pair's lifetime aggregates and REPLACE the previous implicit
entry; an explicit outcome retracts the implicit and supersedes it for good, and
freezes the pair's aggregates as the fit's features (what the user did BEFORE
deciding predicts the decision; what they did after is the decision's echo).

A decided card (liked, saved, or not for me) leaves the candidate pool for every
policy and surface: the deck hides it and the catalog's buttons are toggles, so
it cannot be decided again. The first draft kept serving decided cards and
counted each re-press as a fresh hit; that was most of the measured lift.

The personal feed is the backend's: the tag score with the co-occurrence
discount, plus the clock's bonus, plus the support of the user's neighbours who
saved the event, each from the same offline pass that rebuilds the crowd table.

The offline/online split, demonstrated: per-reaction updates touch one user's
totals (online); the offline pass recomputes the population tastes from
everyone's totals and refits the engagement weights from the accumulated
(aggregates, converted?) pairs, shrinking toward the hand-set priors, with the
new weights applying to implicit values from then on. In PRODUCTION the offline
pass runs nightly (the `ranker` one-shot / CronJob). In the SIMULATION it runs
every OFFLINE_EVERY_DAYS days instead, so each pass lands as a visible step in
the charts rather than a continuous blur; the report says so.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from recommender import engagement, pecking

from . import behave
from .events import TOPICS, Event, corpus, season_extras
from .seeds import rng as seeded
from .users import SEASON_TOPIC, SHIFT_FRACTION, SynthUser, affinity, population, shift_day_for

POLICIES = ("random", "chronological", "population", "personalized", "oracle")
# Policies that maintain totals: the two whose rankings read them. The other
# three need none, which is faithful — a shuffle has no model to update.
LEARNING = {"population", "personalized"}
CROWD_SLOTS = True          # the personal feed's alternate exploration slot shows the crowd's best pick
OFFLINE_EVERY_DAYS = 4      # the sim's offline-pass cadence (production: nightly); never lands on the shift day
FIT_SAMPLE = 1500           # pairs per refit; keeps the pure-python fit quick
SEASON_SUPPLY = 1.3         # the shift scenario: the season's topic gets this many times its share of new
                            # events from the shift day, which lifts the smallest scene toward a typical
                            # favourite's share, no more: a bigger boost hands the ceiling more great cards
                            # than it had before the shift, and the oracle's line would climb at the shift
PRE_SEEN = 0.6              # before day 0: the chance a session put an already-published card in front of a user
FIT_ITERS = 250

# A deliberately miscalibrated engagement ladder: the naive "all engagement is
# interest" mistake a first draft would ship. Dwell is overweighted, an active
# dismissal reads as fascination (a pass IS engagement, naively), and being
# shown again and again without a touch counts for nothing. bias, detail, link
# and rank keep their shipped values, so the error is believable, not a strawman.
# Kept for the ladder-robustness TEST (the finding: the architecture self-heals,
# the refit's own contribution is within noise); the report's robustness chart
# is the wrong-crowd-beliefs scenario below, which is the story a reader needs.
NAIVE_PRIORS: dict[str, float] = {
    "bias": -1.4, "dwell": 2.8, "detail": 1.3, "link": 2.0,
    "pass_": 1.2, "seen_unmoved": 0.0, "rank": -0.35,
}

# The robustness scenario's wrong starting beliefs about the crowd: the team
# guesses that most users want lecture-style academic events (roughly 6 in 10),
# when in this population the real share with any appetite for them is closer
# to 4 in 10 (academic + tech-head + generalist archetype weights). Seeded into
# population_tastes before day 0, exactly like hand-written beliefs shipped at
# launch. The personalized run heals through two real mechanisms: each user's
# own outcomes override the prior through the confidence curve, and the nightly
# population recompute replaces the wrong table with what people actually did.
# The `static` policy keeps these beliefs forever: the ranking that never checks.
WRONG_BELIEFS: dict[str, float] = {
    "academic": 0.9, "lecture": 0.8, "seminar": 0.8, "colloquium": 0.7,
    "research": 0.7, "policy": 0.5, "virtual": 0.2,
    "social": -0.3, "party": -0.3, "mixer": -0.25, "free-food": -0.2, "evening": -0.15,
}


@dataclass
class Pair:
    """One (user, event): lifetime aggregates plus what the totals carry for it."""
    aggs: dict = field(default_factory=lambda: {
        "impressions": 0, "dwell_ms": 0, "details": 0, "links": 0, "passes": 0})
    rank_sum: int = 0
    implicit: tuple[float, datetime, float] | None = None
    explicit: tuple[str, datetime] | None = None
    frozen: dict | None = None  # the aggregates as they stood when the pair was decided


class History:
    """One user's pair states and totals: the backend's write path, in memory."""

    def __init__(self, weights_ref: dict):
        self.totals = pecking.Totals()
        self.pairs: dict[int, Pair] = {}
        self.positives: set[int] = set()  # events this user currently has a positive outcome on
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
        if pair.frozen is None:
            pair.frozen = self._agg(pair)  # the fit sees the pair as it was when decided
        pecking.update(self.totals, outcome, at, event.bag, previous=pair.explicit)
        pair.explicit = (outcome, at)
        if outcome in ("going", "interested"):
            self.positives.add(event.id)
        else:
            self.positives.discard(event.id)

    def tastes(self, now: datetime, pop: dict[str, float] | None) -> pecking.Tastes:
        if self.totals.as_of is not None and now > self.totals.as_of:
            pecking.decay(self.totals, now)
        return pecking.Tastes(self.totals, population=pop)

    def fit_rows(self):
        """(aggregates, ended in an explicit positive) per shown pair, for the fit:
        a decided pair's aggregates as frozen at the decision (the backend cuts the
        signal log at the action's time), a live pair's as they stand."""
        for pair in self.pairs.values():
            if pair.aggs["impressions"] or pair.aggs["dwell_ms"]:
                label = pair.explicit is not None and pair.explicit[0] in ("going", "interested")
                yield (pair.frozen if pair.frozen is not None else self._agg(pair)), label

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
                rows.append((pecking.LADDER[pair.explicit[0]], pair.explicit[1], 1.0, events[eid].bag, "explicit"))
            elif pair.implicit is not None:
                v, at, c = pair.implicit
                rows.append((v, at, c, events[eid].bag, "implicit"))
        return pecking.rebuild_values(rows, now)


def _pre_decided(user: SynthUser, events: list[Event], seed: int) -> set[int]:
    """The simulation starts mid-semester: a card published before day 0 may already
    have been decided on, with a chance that grows with how long it has been up and
    how much the user wants it (the same decision rule, at a flat chance of having
    been seen per session). Without this the day-0 pool is an untouched three weeks'
    worth of events whose cream every policy skims for the first fortnight, and the
    ceiling's line slides down to its steady level instead of sitting on it. The
    same set for every policy (the dice are keyed on the user and the event), and
    nothing is learned from it: these users still start with no history."""
    gone: set[int] = set()
    rate = user.traits["sessions_per_week"] / 7.0
    for e in events:
        if e.published >= 0:
            continue
        a = affinity(user, e, 0, seed)
        p_going, p_interested, p_disliked = behave.press_probabilities(a, user.traits, "deck")
        decide = p_going + (1.0 - p_going) * (p_interested + (1.0 - p_interested) * p_disliked)
        exposures = -e.published * rate * PRE_SEEN
        if seeded(seed, "pre", user.id, e.id).random() < 1.0 - (1.0 - decide) ** exposures:
            gone.add(e.id)
    return gone


def user_groups(user: SynthUser) -> list[str]:
    """The kinds of user the report compares: the scene they come from, how often
    they press a button at all, and which page they mostly browse on."""
    explicit = user.traits["explicitness"]
    presses = "rarely" if explicit < 0.15 else "sometimes" if explicit < 0.35 else "often"
    page = "the deck" if user.traits["flit_pref"] >= 0.5 else "the grid"
    return [f"scene: {user.archetype}", f"presses buttons {presses}", f"browses mostly on {page}"]


def _support(user_id: int, neighbour_table: dict, histories: dict) -> dict[int, float]:
    """What the backend's feed sums per event: the similarities of this user's
    neighbours who currently have a positive outcome on it."""
    support: dict[int, float] = {}
    for nid, s in neighbour_table.get(user_id, []):
        for eid in histories[nid].positives:
            support[eid] = support.get(eid, 0.0) + s
    return support


def _rank(policy: str, user: SynthUser, upcoming: list[Event], day: int, now: datetime,
          history: History | None, pop: dict[str, float], seed: int, *,
          similarity: dict | None = None, support: dict[int, float] | None = None,
          vary_weight: float = pecking.DEFAULT.vary_weight) -> list[Event]:
    """One feed, the backend's way (app/ranking.py): the tag score with the
    co-occurrence discount, the clock's bonus and the neighbours' support summed
    (pecking.rank), then the exploration pass on top."""
    if policy == "random":
        order = list(upcoming)
        seeded(seed, "shuffle", user.id, day).shuffle(order)
        return order
    if policy == "chronological":
        return sorted(upcoming, key=lambda e: (e.start, e.id))
    if policy == "oracle":
        return sorted(upcoming, key=lambda e: (-affinity(user, e, day, seed, systematic_only=True),
                                               e.start, e.id))
    if policy in ("population", "static"):
        # Both rank everyone by the same crowd table. population's table is
        # recomputed at the offline pass; static's is whatever it started with,
        # forever. Neither has personal totals, so the exploration pass is the
        # crowd's category spread, exactly what a user with no history gets in production.
        totals = pecking.Totals()
        tastes = pecking.Tastes(totals, population=pop)
    else:
        totals = history.totals
        tastes = history.tastes(now, pop)
    by_id = {e.id: e for e in upcoming}
    ranked = pecking.rank([e.as_rankable() for e in upcoming], tastes, similarity, now=now, support=support)
    if policy in ("personalized", "population", "static"):
        # The backend's exploration pass (app/ranking.py), mirrored exactly: a user
        # with no evidence gets slots in proportion to the crowd's tastes (spread);
        # one with evidence gets variety over what each card's score rests on
        # (vary, on the cards' attribution); and every fifth card near the top is a
        # newcomer. bag[0] is the event's category, as the backend's facet is the
        # category the card shows. Simulated users have no profile and no friends, so
        # the backend's stated picks and friends' term are nothing here.
        facet = lambda r: by_id[r["id"]].bag[0]  # noqa: E731
        crowd_scores: dict[int, float] = {}
        if pop:
            crowd_tastes = pecking.Tastes(pecking.Totals(), population=pop)
            crowd_scores = {r["id"]: pecking.score(r["tags"], crowd_tastes, similarity) for r in ranked}
        if not pecking.has_evidence(totals):
            typical: dict[str, float] = {}
            if crowd_scores:
                total: dict[str, float] = {}
                count: dict[str, int] = {}
                for r in ranked:
                    total[facet(r)] = total.get(facet(r), 0.0) + crowd_scores[r["id"]]
                    count[facet(r)] = count.get(facet(r), 0) + 1
                typical = {c: total[c] / count[c] for c in total}
            # Shares follow the crowd's taste for the category itself (its slug's entry
            # in the crowd table, which moves only at a pass); the mean score over the
            # category's current events is the fallback for a slug the table lacks.
            weight = (lambda c: pop.get(c, typical.get(c, 0.0))) if (pop or typical) else None  # noqa: E731
            ranked = pecking.spread(ranked, facet, weight=weight)
        else:
            # The newcomer slot is for a feed ranked by the user's own evidence;
            # the spread above already keeps every category on a no-evidence feed.
            terms: dict[int, list] = {}

            def attribution(r):
                if r["id"] not in terms:
                    terms[r["id"]] = pecking.attribution(r["tags"], tastes, start_time=r["start_time"], now=now,
                                                         support=(support or {}).get(r["id"], 0.0),
                                                         similarity=similarity)
                return terms[r["id"]]

            ranked = pecking.vary(ranked, lambda r: sum(t["value"] for t in attribution(r)),
                                  lambda r: pecking.drivers(attribution(r)), weight=vary_weight)
            crowd = None
            if CROWD_SLOTS and policy == "personalized" and crowd_scores:
                crowd = lambda r: crowd_scores.get(r["id"], 0.0)  # noqa: E731
            known = (lambda f: tastes.familiarity(f, now)) if policy == "personalized" else None  # noqa: E731
            ranked = pecking.explore_slots(ranked, facet, crowd=crowd, known=known)
    return [by_id[r["id"]] for r in ranked]


def run(users_n: int = 60, events_n: int = 400, days: int = 14, seed: int = 7, *,
        shift: bool = True, refit: bool = True,
        engagement_priors: dict[str, float] | None = None,
        fit_shrink_pairs: float | None = None,
        initial_population: dict[str, float] | None = None,
        offline_every_days: int = OFFLINE_EVERY_DAYS,
        probe=None,
        policies: tuple[str, ...] = POLICIES,
        vary_weight: float = pecking.DEFAULT.vary_weight) -> dict:
    """Simulate the chosen policies over the same population; return raw results.

    Scenario knobs: `shift=False` runs the identical population with no mid-sim
    interest shift (the clean learning story); `refit=False` keeps the starting
    weights for the whole run (the refit-neutrality check); `engagement_priors`
    starts the personalized policy from a different ladder (the ladder-robustness
    test starts it from NAIVE_PRIORS) and is also what the refit shrinks toward,
    since the system believes its priors, wrong or not. `fit_shrink_pairs`
    overrides engagement.fit's prior pull for that scenario. `initial_population`
    seeds the crowd table every ranking starts from (the wrong-beliefs scenario
    seeds WRONG_BELIEFS); the offline pass replaces it for the learning policies,
    while the `static` policy keeps it for the whole run. `offline_every_days`
    is the pass cadence: production runs it nightly, the sim spaces it out so
    each pass is visible.
    """
    t0 = datetime(2026, 11, 2, tzinfo=timezone.utc)
    # In the shift scenario the campus organizes more of the season's topic, every
    # extra event listed on or after the shift day; before it, both scenarios have
    # the same calendar and the same people, so nothing of the shift shows early.
    events = corpus(events_n, days, seed, t0=t0)
    if shift:
        events += season_extras(events_n, days, seed, SEASON_TOPIC, shift_day_for(days), SEASON_SUPPLY, t0=t0)
    by_id = {e.id: e for e in events}
    people = population(users_n, days, seed,
                        shift_fraction=SHIFT_FRACTION if shift else 0.0)
    shifted = [u for u in people if u.shift_day is not None]
    # The users who shift in the shift scenario, tracked in BOTH scenarios: in the
    # no-shift run their series is the counterfactual (the same people, nothing
    # changed), and up to the shift day it must equal the shift run's exactly.
    tracked = {u.id for u in population(users_n, days, seed) if u.shift_day is not None}
    exposure_policies = [p for p in ("personalized", "population") if p in policies]
    # The pass runs at the end of a pass night; its effect shows the next morning.
    pass_days = [d + 1 for d in range(days) if (d + 1) % offline_every_days == 0 and d + 1 < days]

    out: dict = {
        "config": {"users": users_n, "events": events_n, "days": days, "seed": seed,
                   "shift": shift, "refit": refit, "policies": list(policies),
                   "priors": "naive" if engagement_priors else "shipped",
                   "vary_weight": vary_weight,
                   "beliefs": "seeded" if initial_population else "learned"},
        # hit10 and engagement are EXPECTED rates: each seen card counts its chance of
        # a press under the users' own decision rule (behave.positive_probability),
        # so a line moves only when the ranking or the users do, never on a coin
        # flip. The presses that actually happened are the *_realized series and
        # agree on average; the learning itself runs on them.
        "policies": {p: {"hit10": [], "hit10_realized": [], "engagement": [], "engagement_realized": [],
                         "pairwise": [], "cum_positives": [], "top10_slots": [],
                         # How varied the top ten is: distinct organizers, distinct topics.
                         "top10_sources": [], "top10_topics": []} for p in policies},
        # Settled top-ten hit rate by kind of user (user_groups), over the last third
        # of the run: {policy: {group: {"hits", "slots", "users"}}}. Pooled across
        # campuses by synth/batch.py.
        "subgroups": {},
        "adaptation": {"shift_day": shifted[0].shift_day if shifted else None,
                       "shifted_users": len(shifted),
                       "tracked_users": len(tracked),
                       # The chart's series: the shifted users' top-10 hit rate
                       # under every policy, the learning chart's measure on the
                       # people whose taste changed. Exposure (how much of the
                       # top-10 is their current favourite's topic) is kept for
                       # the prose; it is a different quantity.
                       "hit10": {p: [] for p in policies},
                       "exposure": {p: [] for p in exposure_policies}},
        "fit": {},
        # The offline cadence, for the charts' markers. Production runs the pass
        # nightly; the sim spaces it out so each pass lands as a visible step.
        "offline": {"every_days": offline_every_days, "pass_days": pass_days, "refits": [],
                    # The crowd table's taste for the season's topic after each pass:
                    # the table learns gradually, the sorted feed turns in one step.
                    "season_taste": []},
    }

    # The crowd table is one production artifact: the offline pass computes it
    # from EVERYONE's real histories, and every user in production has the
    # personalized feed. So the population baseline ranks by the tables the
    # personalized run's passes produced (personalized therefore runs first),
    # not by a table learned in a world where nobody ever saw what the crowd
    # ignores. A counterfactual crowd-only world could never learn a shift
    # toward a topic it never shows, which says nothing about the real system.
    shared_tables: dict[int, dict[str, float]] = {}
    shared_sim: dict[int, dict] = {}
    settled_from = days - max(1, days // 3)
    for policy in sorted(policies, key=lambda p: p != "personalized"):
        user_hits: dict[int, list[float]] = {u.id: [0.0, 0] for u in people}
        weights_ref = {"w": dict(engagement_priors) if engagement_priors else None}
        histories = {u.id: History(weights_ref) for u in people} if policy in LEARNING else {}
        decided: dict[int, set[int]] = {u.id: _pre_decided(u, events, seed) for u in people}  # per policy
        similarity: dict | None = None   # the tag discount table, from the first offline pass on
        neighbour_table: dict = {}       # who shares whose tastes, likewise
        # Every ranking starts from the seeded crowd beliefs, when given. The
        # learning policies overwrite them on the first nightly recompute; the
        # static policy never does, which is the point of it.
        pop_tastes: dict[str, float] = dict(initial_population or {})
        fit_log: list[dict] = []
        cum_positives = 0

        for day in range(days):
            day_hits = day_top10 = day_pos = day_imp = 0
            day_hits_exp = day_pos_exp = shift_hits_exp = 0.0
            day_sessions = day_sources = day_topics = 0
            day_pairs_right = day_pairs = 0
            exposure_hits = exposure_slots = 0
            shift_hits = shift_top10 = 0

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
                # A decided card cannot be decided again (the deck hides it, the catalog's
                # buttons are toggles), so it leaves the pool for every policy alike.
                upcoming = [e for e in events if e.published <= day and e.start >= now
                            and e.id not in decided[user.id]]
                support = _support(user.id, neighbour_table, histories) if policy == "personalized" else None
                ranked = _rank(policy, user, upcoming, day, now, history, pop_tastes, seed,
                               similarity=similarity, support=support, vary_weight=vary_weight)
                day_sessions += 1
                day_sources += len({e.source for e in ranked[:10]})
                day_topics += len({e.topic for e in ranked[:10]})
                if probe is not None and day == days - 1:
                    probe(policy, user, ranked, history, pop_tastes)  # diagnostics only

                # Adaptation telemetry: how much of the top-10 the ranker gives
                # to a shifted user's CURRENT interest (their old favourite
                # before the shift day, the new one from it), measured on what
                # was RANKED, not what happened to be seen, so it isolates the
                # policy. Tracked from day 0: the chart should read high before
                # the shift, drop when the interest changes under the ranker,
                # then recover as each policy catches on (or fails to).
                if policy in exposure_policies and user.new_topic:
                    current = user.new_topic if day >= user.shift_day else user.old_topic
                    top = ranked[:10]
                    exposure_slots += len(top)
                    exposure_hits += sum(1 for e in top if e.topic == current)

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
                    reaction = behave.react(rng, a, user.traits, surface, position)
                    if leave_open and seen_count == budget:
                        reaction.dwell_ms = behave.left_open_dwell_ms(rng)
                    seen_cards.append((position, event, reaction))
                    if history:
                        history.see(event, now, position, reaction)
                    if reaction.explicit:
                        decided[user.id].add(event.id)

                    day_imp += 1
                    positive = reaction.explicit in ("going", "interested")
                    p_pos = behave.positive_probability(a, user.traits, surface)
                    day_pos += int(positive)
                    day_pos_exp += p_pos
                    cum_positives += int(positive)
                    if position < 10:
                        day_top10 += 1
                        day_hits += int(positive)
                        day_hits_exp += p_pos
                        if day >= settled_from:
                            user_hits[user.id][0] += p_pos
                            user_hits[user.id][1] += 1
                        if user.id in tracked:
                            shift_top10 += 1
                            shift_hits += int(positive)
                            shift_hits_exp += p_pos

                # Pairwise accuracy: among this session's explicit outcomes, how
                # often did the ranking put a yes above a no?
                pos_ranks = [p for p, _, r in seen_cards if r.explicit in ("going", "interested")]
                neg_ranks = [p for p, _, r in seen_cards if r.explicit == "disliked"]
                for pr in pos_ranks:
                    for nr in neg_ranks:
                        day_pairs += 1
                        day_pairs_right += int(pr < nr)

            # The offline pass: everything production's nightly `--offline` does
            # (recompute the crowd's tastes, refit the engagement weights,
            # rebuild under them), on the sim's spaced-out cadence so each pass
            # shows up in the charts. Only meaningful where totals exist.
            if policy in LEARNING and (day + 1) % offline_every_days == 0:
                t_pass = t0 + timedelta(days=day + 1)
                tastes_now = {u.id: histories[u.id].tastes(t_pass, None) for u in people}
                pop_tastes = pecking.population_tastes(tastes_now.values())
                if policy == "personalized":
                    # The rest of the nightly pass: which tags ride the same events
                    # (the discount) and who shares whose tastes (the neighbours).
                    similarity = pecking.cooccurrence(e.bag for e in events if e.published <= day)
                    neighbour_table = pecking.neighbours(tastes_now)
                    shared_tables[day] = pop_tastes
                    shared_sim[day] = similarity
                    out["offline"]["season_taste"].append(
                        {"day": day + 1, "taste": round(pop_tastes.get(TOPICS[SEASON_TOPIC][0], 0.0), 3)})
                elif policy == "population" and day in shared_tables:
                    pop_tastes = shared_tables[day]
                    similarity = shared_sim.get(day)
                if policy == "personalized" and refit:
                    rows = [row for u in people for row in histories[u.id].fit_rows()]
                    sample = seeded(seed, "fit", day).sample(rows, min(len(rows), FIT_SAMPLE))
                    start = engagement_priors or engagement.PRIORS
                    fitted, info = engagement.fit(
                        sample, priors=start, iters=FIT_ITERS,
                        **({"shrink_pairs": fit_shrink_pairs} if fit_shrink_pairs else {}))
                    out["offline"]["refits"].append(
                        {"day": day + 1, "learned": fitted is not None, "n": info.get("n")})
                    if fitted is not None:
                        from .metrics import weights_auc  # no cycle: metrics is leaf
                        weights_ref["w"] = fitted
                        info["day"] = day + 1
                        info["prior_auc"] = round(weights_auc(sample, start) or 0.0, 4)
                        out["fit"] = {"weights": fitted, "info": info, "priors": dict(start)}
                        # The backend's rebuild recomputes every pair's implicit
                        # value under the new weights; mirror it.
                        for u in people:
                            histories[u.id].reweight(by_id)

            m = out["policies"][policy]
            m["hit10"].append(day_hits_exp / day_top10 if day_top10 else None)
            m["hit10_realized"].append(day_hits / day_top10 if day_top10 else None)
            out["adaptation"]["hit10"][policy].append(shift_hits_exp / shift_top10 if shift_top10 else None)
            m["engagement"].append(day_pos_exp / day_imp if day_imp else None)
            m["engagement_realized"].append(day_pos / day_imp if day_imp else None)
            m["pairwise"].append(day_pairs_right / day_pairs if day_pairs else None)
            m["cum_positives"].append(cum_positives)
            m["top10_slots"].append(day_top10)
            m["top10_sources"].append(day_sources / day_sessions if day_sessions else None)
            m["top10_topics"].append(day_topics / day_sessions if day_sessions else None)
            if policy in exposure_policies:
                out["adaptation"]["exposure"][policy].append(
                    exposure_hits / exposure_slots if exposure_slots else None)

        groups: dict[str, dict] = {}
        for u in people:
            hits, slots = user_hits[u.id]
            for g in user_groups(u):
                cell = groups.setdefault(g, {"hits": 0.0, "slots": 0, "users": 0})
                cell["hits"] += hits
                cell["slots"] += slots
                cell["users"] += 1
        out["subgroups"][policy] = groups

        if policy == "personalized":
            # The system's settled picture of the crowd, for seeding the
            # right-beliefs reference run in the robustness scenario.
            out["population_tastes_final"] = dict(pop_tastes)
            # The --check invariant, in-process: incremental totals == rebuild, in
            # both channels (the backend's check compares the same ten numbers).
            now = t0 + timedelta(days=days)
            worst = 0.0
            for u in people[:10]:
                live = histories[u.id].totals
                if live.as_of is not None and now > live.as_of:
                    pecking.decay(live, now)
                rebuilt = histories[u.id].rebuild(now, by_id)
                worst = max(worst, abs(live.W - rebuilt.W), abs(live.R - rebuilt.R), abs(live.Q - rebuilt.Q),
                            abs(live.Wi - rebuilt.Wi), abs(live.Ri - rebuilt.Ri), abs(live.Qi - rebuilt.Qi))
                for slug in set(live.tags) | set(rebuilt.tags):
                    a = live.tags.get(slug, pecking.TagTotals())
                    b = rebuilt.tags.get(slug, pecking.TagTotals())
                    worst = max(worst, abs(a.D - b.D), abs(a.R - b.R), abs(a.Di - b.Di), abs(a.Ri - b.Ri))
            out["rebuild_max_difference"] = worst

    out["adaptation"].update(_days_to_adapt(out["adaptation"]))
    return out


def _days_to_adapt(adaptation: dict) -> dict:
    """Milestones after the shift, in days, on the shifted users' top-10 hit
    rate. `back_ahead` — the personalized feed again beats the crowd ranking for
    them; right after the shift it can be WORSE, because it is still confidently
    serving the old favourite. `recovered` — it is back within a fifth of its
    own pre-shift level. `pre_shift` and `floor` are the levels the report
    quotes."""
    shift_day = adaptation["shift_day"]
    series = adaptation.get("hit10") or {}
    if shift_day is None or "personalized" not in series or "population" not in series:
        return {"back_ahead": None, "recovered": None, "pre_shift": None, "floor": None}
    pers, pop = series["personalized"], series["population"]
    before = [v for v in pers[max(0, shift_day - 3):shift_day] if v is not None]
    pre_shift = sum(before) / len(before) if before else None
    floor = min((v for v in pers[shift_day:shift_day + 3] if v is not None), default=None)
    back_ahead = recovered = None
    for i in range(shift_day, min(len(pers), len(pop))):
        a, b = pers[i], pop[i]
        if a is None:
            continue
        if back_ahead is None and b is not None and a >= b:
            back_ahead = i - shift_day
        if recovered is None and pre_shift and a >= 0.8 * pre_shift:
            recovered = i - shift_day
    return {"back_ahead": back_ahead, "recovered": recovered,
            "pre_shift": pre_shift, "floor": floor}
