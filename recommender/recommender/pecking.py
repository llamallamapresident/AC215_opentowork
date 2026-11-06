"""Pecking Order: Yardbird's tag-based ranking, as pure functions.

Part 2 of DESIGN.md made runnable, sections 2.1 to 2.6. Dicts and dataclasses in,
numbers out: no database, no HTTP, and no clock of its own, so every function that
needs the time takes it. The backend (app/ranking.py) reads the stored totals, calls
these, and sorts.

Words used here:

- An *outcome* is what a user did about one event, the latest action winning:
  "going" (+2), "interested" (+1, also the "I'm interested" heart) or "disliked" (-2).
  "ignored" (0) is in the ladder for when impressions exist (PLAN.md, v4); nothing
  writes it yet. Each outcome carries a weight that halves every `half_life_days`,
  so an old reaction counts for less but never changes value.
- *Totals* are the decayed sums per user and per (user, tag) that everything else
  is computed from (2.2), in two channels: explicit outcomes (W, R, Q and D, R) and
  implicit pseudo-outcomes from engagement (Wi, Ri, Qi and Di, Ri). They are a
  cache of the history: `update` moves them one outcome at a time, `rebuild`
  recreates them from scratch, and the two must agree.
- A *taste* is how a user leans toward one tag, after centring on their own habits
  (2.3) and shrinking toward a prior (2.4). `Tastes` computes them on demand, so a
  tag the user has never met gets the prior its neighbours imply, or 0.
- A *score* combines the tastes of an event's tags (2.5): noise cut, similar tags
  discounted, positives and negatives combined separately with a p-norm. The total
  a feed sorts by adds two more parts (`components`): the clock's small bonus for
  an event coming up soon, and the support of the user's *neighbours* (people whose
  tastes look like theirs) who saved the event. Each part is kept apart so the feed
  can say why a card is there.
- *Similarity* is a sparse mapping `{tag: {other: M}}` with M in [0, 1]. The nightly
  pass fills it from co-occurrence (`cooccurrence`: which tags ride the same events)
  and the feed uses it for the discount only. None means the identity: no discount,
  no inheritance. Inheritance waits for the encoder vectors of DESIGN.md 2.8.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from .engagement import implicit as _implicit

__all__ = [
    "LADDER", "Knobs", "DEFAULT", "Totals", "TagTotals", "Tastes",
    "resolve", "decay_factor", "decay", "update", "retract", "rebuild", "centre", "score", "rank",
    "update_value", "retract_value", "rebuild_values", "explore_strength", "diversify", "explore_slots",
    "spread", "vary", "drivers", "rank_with_scores", "time_bonus", "neighbour_bonus", "components", "total", "attribution", "cooccurrence",
    "neighbours",
]

# The ladder (2.1). Values, never changed by decay.
LADDER: dict[str, float] = {"going": 2.0, "interested": 1.0, "ignored": 0.0, "disliked": -2.0}

_EPS = 1e-12

# The implicit value of the look that says nothing: a card seen once and left alone,
# under the engagement model's hand-set weights (2 * sigmoid(bias) - 1, about -0.6). A
# new user's typical look starts here (`centre_implicit`), so a short glance reads as
# the mild no it is and a long read as interest. Starting it at 0 made every card a
# new user moved past a firm no for every tag on it, and the tags on most cards (in
# person, academic) piled those up: a fresh account was told "You often pass on in
# person events" a minute after hearting one. The nightly refit keeps the weights near
# their priors (shrunk as if by 400 agreeing pairs), so the priors' value stands.
IMPLICIT_NEUTRAL = _implicit({"impressions": 1})[0]


@dataclass(frozen=True)
class Knobs:
    """The knobs of 2.9 with their defaults."""
    half_life_days: float = 21.0  # H: an outcome's weight halves every this many days
    explore_half_life_days: float = 7.0  # how fast "I know this category" fades without fresh evidence
    m: float = 10.0               # imaginary outcomes (mean 0, spread 1) behind a user's centre
    k: float = 3.0                # imaginary neutral outcomes behind each tag taste
    tau: float = 0.1              # tastes smaller than this are noise when scoring
    p: float = 2.0                # 1 is a plain sum, large is the single best tag
    lam: float = 1.0              # cost of a disliked tag against a liked one
    implicit_spread: float = 0.5  # prior spread of the implicit channel (values live in [-1, 1])
    implicit_neutral: float = IMPLICIT_NEUTRAL  # where a user's typical look starts (the imaginary outcomes' mean)
    sigma_floor: float = 0.5      # the explicit scale never gets finer than half a ladder step (2.3)
    time_weight: float = 0.2      # the clock's say: this much added to an event starting right now
    time_scale_days: float = 7.0  # the clock's bonus fades by e every this many days out
    neighbour_weight: float = 0.4 # the most "people with tastes like yours saved this" can add
    # Score points a card loses per unit of resemblance to the cards just placed (vary). Chosen on
    # the synthetic population (2026-11-05, four campuses): 0 / 0.25 / 0.4 / 0.6 gave a top-ten hit
    # rate of 23.5 / 22.8 / 22.4 / 21.8% and 4.15 / 4.34 / 4.43 / 4.64 organizers in the top ten.
    # Simulated users never tire of sameness, so there variety can only cost; 0.4 buys a visibly
    # varied deck for about a point.
    vary_weight: float = 0.4


DEFAULT = Knobs()

Similarity = Mapping[str, Mapping[str, float]]


def similarity_of(sim: Similarity | None, t: str, u: str) -> float:
    """M_tu: 1 on the diagonal, 0 for anything the mapping does not list, symmetric."""
    if t == u:
        return 1.0
    if not sim:
        return 0.0
    return max(sim.get(t, {}).get(u, 0.0), sim.get(u, {}).get(t, 0.0))


# -- 2.1 one outcome per (user, event) ----------------------------------------------------

def resolve(rsvp_status: str | None, rsvp_at: datetime | None,
            interaction: str | None, interaction_at: datetime | None) -> tuple[str, datetime] | None:
    """The one outcome for a (user, event) pair, from what the two history tables hold.

    The current RSVP wins if there is one; otherwise the latest interaction. `like` is
    "interested", `dislike` is "disliked", and `skip` (the heart taken back) is no
    signal at all, like no row. Returns (outcome, when) or None.
    """
    if rsvp_status in ("going", "interested"):
        if rsvp_at is None:
            raise ValueError("an RSVP outcome needs its time")
        return rsvp_status, rsvp_at
    if interaction in ("like", "dislike"):
        if interaction_at is None:
            raise ValueError("an interaction outcome needs its time")
        return ("interested" if interaction == "like" else "disliked"), interaction_at
    return None


# -- 2.2 totals: decay, update, rebuild --------------------------------------------------

@dataclass
class TagTotals:
    """Per (user, tag), in two channels. Explicit outcomes (the ladder) in D and R;
    implicit pseudo-outcomes (engagement) in Di and Ri. Kept apart because each
    channel is centred on the user's own typical value for THAT channel: an
    enthusiast's explicit mean is high, and reading their engaged-but-unclicked
    cards against it would make a lurker-style interest look lukewarm."""
    D: float = 0.0   # sum of weights over the user's explicit outcomes carrying this tag
    R: float = 0.0   # sum of weight times value, explicit
    Di: float = 0.0  # the same, implicit pseudo-outcomes
    Ri: float = 0.0
    last_at: datetime | None = None  # when this tag last saw evidence of any kind


@dataclass
class Totals:
    """One user's running totals, all decayed to `as_of`."""
    as_of: datetime | None = None
    W: float = 0.0  # sum of weights, explicit outcomes
    R: float = 0.0  # sum of weight times value
    Q: float = 0.0  # sum of weight times value squared
    Wi: float = 0.0  # the same three, implicit pseudo-outcomes
    Ri: float = 0.0
    Qi: float = 0.0
    tags: dict[str, TagTotals] = field(default_factory=dict)


def _days(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 86400.0


def decay_factor(days: float, knobs: Knobs = DEFAULT) -> float:
    """2^(-days / H): what a weight is multiplied by after `days` more days."""
    return 2.0 ** (-days / knobs.half_life_days)


def decay(totals: Totals, to: datetime, knobs: Knobs = DEFAULT) -> Totals:
    """Bring every total forward to `to`. Exact in any number of steps, because
    2^-(a+b)/H = 2^-a/H * 2^-b/H; that is why the decay is exponential."""
    if totals.as_of is None:
        totals.as_of = to
        return totals
    if to < totals.as_of:
        raise ValueError("totals cannot be decayed backwards in time")
    d = decay_factor(_days(totals.as_of, to), knobs)
    totals.W *= d
    totals.R *= d
    totals.Q *= d
    totals.Wi *= d
    totals.Ri *= d
    totals.Qi *= d
    for tt in totals.tags.values():
        tt.D *= d
        tt.R *= d
        tt.Di *= d
        tt.Ri *= d
    totals.as_of = to
    return totals


def update(totals: Totals, outcome: str, at: datetime, tags: Iterable[str],
           previous: tuple[str, datetime] | None = None, knobs: Knobs = DEFAULT) -> Totals:
    """One new outcome for a (user, event) pair, in place (2.2).

    `previous` is the outcome this one replaces on the same pair, if any; its
    contribution is subtracted first, which is what makes "the latest action wins"
    true in the totals. The subtraction uses the event's tags as they are now, so a
    re-tagged event drifts a little until the next `rebuild`.

    An `at` earlier than the totals' `as_of` is fine: the outcome simply enters with
    the weight it has already decayed to.
    """
    r = _value(outcome)
    to = _forward(totals, at, knobs)
    w = decay_factor(_days(at, to), knobs)
    wo, ro = _old(previous, to, knobs)
    return _apply(totals, w, r, wo, ro, tags, at=at)


def retract(totals: Totals, previous: tuple[str, datetime], at: datetime, tags: Iterable[str],
            knobs: Knobs = DEFAULT) -> Totals:
    """The pair's outcome is withdrawn with nothing in its place: an RSVP deleted with no
    like or dislike behind it, or the heart taken back. Its contribution leaves the
    totals, as of `at`."""
    to = _forward(totals, at, knobs)
    wo, ro = _old(previous, to, knobs)
    return _apply(totals, 0.0, 0.0, wo, ro, tags)


# Implicit (engagement-derived) pseudo-outcomes: a raw value in [-1, 1] from
# recommender/engagement.py, counted with less than a full outcome's confidence.
# Same totals, same decay; only the entry weight is w = confidence * decay.

def update_value(totals: Totals, value: float, at: datetime, tags: Iterable[str],
                 confidence: float = 1.0, previous: tuple[float, datetime, float] | None = None,
                 knobs: Knobs = DEFAULT) -> Totals:
    """One pseudo-outcome of raw `value`, counted as `confidence` of a real one.

    `previous` is the (value, at, confidence) this replaces on the same pair, so a
    pair's implicit contribution is always its latest estimate, never a pile-up.
    Explicit outcomes keep using `update`; when one lands on a pair, retract the
    pair's implicit contribution with `retract_value` (the explicit supersedes it).
    """
    to = _forward(totals, at, knobs)
    w = confidence * decay_factor(_days(at, to), knobs)
    wo, ro = _old_value(previous, to, knobs)
    return _apply(totals, w, value, wo, ro, tags, implicit=True, at=at)


def retract_value(totals: Totals, previous: tuple[float, datetime, float], at: datetime,
                  tags: Iterable[str], knobs: Knobs = DEFAULT) -> Totals:
    """Remove a pair's implicit contribution with nothing in its place."""
    to = _forward(totals, at, knobs)
    wo, ro = _old_value(previous, to, knobs)
    return _apply(totals, 0.0, 0.0, wo, ro, tags, implicit=True)


def _old_value(previous: tuple[float, datetime, float] | None, to: datetime,
               knobs: Knobs) -> tuple[float, float]:
    """(weight, value) of the implicit entry being replaced, as of `to`."""
    if previous is None:
        return 0.0, 0.0
    value, at, confidence = previous
    return confidence * decay_factor(_days(at, to), knobs), value


def _forward(totals: Totals, at: datetime, knobs: Knobs) -> datetime:
    """Decay the totals to `at` or to their own `as_of`, whichever is later; return it."""
    to = at if totals.as_of is None or at > totals.as_of else totals.as_of
    decay(totals, to, knobs)
    return to


def _old(previous: tuple[str, datetime] | None, to: datetime, knobs: Knobs) -> tuple[float, float]:
    """(weight, value) of the outcome being replaced, as of `to`; (0, 0) when there is none."""
    if previous is None:
        return 0.0, 0.0
    return decay_factor(_days(previous[1], to), knobs), _value(previous[0])


def _apply(totals: Totals, w: float, r: float, wo: float, ro: float, tags: Iterable[str],
           implicit: bool = False, at: datetime | None = None) -> Totals:
    if implicit:
        totals.Wi += w - wo
        totals.Ri += w * r - wo * ro
        totals.Qi += w * r * r - wo * ro * ro
    else:
        totals.W += w - wo
        totals.R += w * r - wo * ro
        totals.Q += w * r * r - wo * ro * ro
    for t in set(tags):
        tt = totals.tags.setdefault(t, TagTotals())
        if implicit:
            tt.Di += w - wo
            tt.Ri += w * r - wo * ro
        else:
            tt.D += w - wo
            tt.R += w * r - wo * ro
        if w > 0 and at is not None and (tt.last_at is None or at > tt.last_at):
            tt.last_at = at
    return totals


def rebuild(outcomes: Iterable[tuple[str, datetime, Iterable[str]]], now: datetime,
            knobs: Knobs = DEFAULT) -> Totals:
    """Totals at `now` from the history: one (outcome, when, tags) per (user, event),
    the latest action only. Computed directly from the sums, not by replaying
    `update`, so the two implementations check each other."""
    return rebuild_values(
        ((_value(outcome), at, 1.0, tags) for outcome, at, tags in outcomes), now, knobs)


def rebuild_values(rows: Iterable[tuple], now: datetime, knobs: Knobs = DEFAULT) -> Totals:
    """The same, from raw (value, when, confidence, tags[, channel]) rows, one per
    (user, event). `channel` is "explicit" or "implicit"; when absent, confidence
    below 1 means implicit (explicit outcomes always enter at 1)."""
    totals = Totals(as_of=now)
    for row in rows:
        r, at, confidence, tags = row[:4]
        implicit = (row[4] == "implicit") if len(row) > 4 else confidence < 1.0
        w = confidence * decay_factor(_days(at, now), knobs)
        _apply(totals, w, r, 0.0, 0.0, tags, implicit=implicit, at=at)
    return totals


def _value(outcome: str) -> float:
    try:
        return LADDER[outcome]
    except KeyError:
        raise ValueError(f"unknown outcome {outcome!r}; one of {sorted(LADDER)}") from None


# -- 2.3 centre, 2.4 tastes -----------------------------------------------------------------

def centre(totals: Totals, knobs: Knobs = DEFAULT) -> tuple[float, float]:
    """(mu, sigma): the user's usual reaction and spread on the explicit ladder, with
    `m` imaginary outcomes of mean 0 and spread 1 mixed in so a short history does
    not swing them (2.3).

    The mean is taken over everything the user was shown, not only what they acted
    on: the cards they looked at and left alone are the ladder's "ignored" rung
    (value 0), exactly as DESIGN.md's example counts them, and they live in the
    implicit channel, so its weight Wi enters the denominator at value 0. Without
    that, the explicit mean is a mean of a self-selected, almost all positive set
    (people act on what they like), it sits near +1 for anyone who mostly presses
    Must go, and a heart (+1) on something new reads as a negative. With it, a
    habitual disliker's dislike still reads milder, a lurker's rare heart still
    stands out, and a heart stays a positive signal for everyone.

    The spread has a floor (`sigma_floor`, half a ladder step). Counting every looked-at
    card at 0 makes the spread shrink with the square root of how much the user has
    browsed, so without the floor a heavy browser's single heart read as six spreads
    and a light user's as one: the same button, six times the evidence. With it a heart
    is worth at most about two spreads, however long the user has been scrolling.
    """
    n = totals.W + totals.Wi + knobs.m
    if n <= _EPS:
        return 0.0, 1.0
    mu = totals.R / n
    var = (totals.Q + knobs.m - mu * totals.R) / n
    return mu, max(math.sqrt(max(var, _EPS)), knobs.sigma_floor)


def centre_implicit(totals: Totals, knobs: Knobs = DEFAULT) -> tuple[float, float]:
    """The same for the implicit channel: the user's usual engagement value and its
    spread. A lurker's typical pair is a quiet no and an engaged pair stands out
    from it; an enthusiast's explicit mean never enters. The imaginary outcomes
    carry the channel's own prior spread, since its values live in [-1, 1], and sit
    at `implicit_neutral`, the look that says nothing, not at 0: the channel's values
    are mostly negative (most cards seen are left alone), so a centre held at 0 read
    every card a new user moved past as a firm no until enough of their own looks
    had pulled it down."""
    n = totals.Wi + knobs.m
    v = knobs.implicit_neutral
    if n <= _EPS:
        return v, knobs.implicit_spread
    total = totals.Ri + knobs.m * v
    mu = total / n
    var = (totals.Qi + knobs.m * (knobs.implicit_spread ** 2 + v * v)) / n - mu * mu
    return mu, math.sqrt(max(var, _EPS))


class Tastes:
    """One user's leaning toward each tag, computed on demand from their totals (2.4).

    `tastes(tag)` is a_ut: confidence times what the data says plus the rest times the
    prior. With `similarity`, a tag the user has never met inherits the similarity-
    weighted average of the tastes they are confident in. With `population` (the
    crowd's taste per tag, computed by the nightly offline pass), a tag the user has
    no opinion of starts from everyone else's: hierarchical shrinkage toward the
    population mean instead of toward zero, so a brand-new user gets the
    population-ranked feed rather than the chronological one, and their own clicks
    take over exactly as fast as the confidence curve says. The user's own
    neighbour prior wins over the population when both exist (it is personal);
    without either, the prior is 0.
    """

    def __init__(self, totals: Totals, similarity: Similarity | None = None, knobs: Knobs = DEFAULT,
                 population: Mapping[str, float] | None = None):
        self.knobs = knobs
        self.similarity = similarity
        self.population = population or {}
        self.mu, self.sigma = centre(totals, knobs)
        self.mu_i, self.sigma_i = centre_implicit(totals, knobs)
        # tag -> (data mean of the centred signal, confidence). Each channel is
        # centred on its own typical value, then the two pool by weight: a tag's
        # evidence is every outcome on it, explicit or engaged, read on one scale.
        self._evidence: dict[str, tuple[float, float]] = {}
        self._weight: dict[str, float] = {}
        self._last_at: dict[str, datetime] = {}
        for tag, tt in totals.tags.items():
            d = tt.D + tt.Di
            if d <= _EPS:
                continue
            if tt.last_at is not None:
                self._last_at[tag] = tt.last_at
            centred = (tt.R - self.mu * tt.D) / self.sigma + (tt.Ri - self.mu_i * tt.Di) / self.sigma_i
            self._evidence[tag] = (centred / d, d / (d + knobs.k))
            self._weight[tag] = d
        self._cache: dict[str, float] = {}

    def evidence(self, tag: str) -> tuple[float, float]:
        """(data mean, confidence) for a tag; (0, 0) when the user has never met it."""
        return self._evidence.get(tag, (0.0, 0.0))

    def weight(self, tag: str) -> float:
        """How much of the user's own evidence a tag rests on, in outcomes: an explicit
        decision counts 1, a card merely seen 0.4, one passed over 0.7, all faded by
        age. The confidence is weight / (weight + k)."""
        return self._weight.get(tag, 0.0)

    def familiarity(self, tag: str, now: datetime) -> float:
        """How well the ranker currently KNOWS this tag, for exploration: the
        evidence confidence, faded by how long ago the tag last saw evidence,
        on the short exploration clock (`explore_half_life_days`). The taste
        itself keeps its longer memory; this only decides whether a category
        deserves another look. A category judged a fortnight ago is unknown
        again, because the user may have changed since: that is exactly how a
        taste shift gets a second chance to show itself."""
        bar_c = self._evidence.get(tag)
        last = self._last_at.get(tag)
        if bar_c is None or last is None:
            return 0.0
        age = max(0.0, _days(last, now))
        return bar_c[1] * 2.0 ** (-age / self.knobs.explore_half_life_days)

    def prior(self, tag: str) -> float:
        """pi_ut: what the user's confident tastes in similar tags suggest (zero-prior
        tastes, so priors never feed on each other); the population's taste for the
        tag when the user's neighbours have nothing to say; 0 without either."""
        if self.similarity:
            num = den = 0.0
            for other, (bar, c) in self._evidence.items():
                if other == tag:
                    continue
                m = similarity_of(self.similarity, tag, other)
                if m <= 0.0:
                    continue
                num += m * c * (c * bar)
                den += m * c
            if den > _EPS:
                return num / den
        return self.population.get(tag, 0.0)

    def __call__(self, tag: str) -> float:
        a = self._cache.get(tag)
        if a is None:
            bar, c = self.evidence(tag)
            a = c * bar + (1.0 - c) * self.prior(tag)
            self._cache[tag] = a
        return a

    def known(self) -> dict[str, float]:
        """Every tag the user has evidence for, with its taste."""
        return {tag: self(tag) for tag in self._evidence}


def population_tastes(users: Iterable[Tastes], k_pop: float = 3.0) -> dict[str, float]:
    """The crowd's taste per tag: the confidence-weighted mean of every user's
    data mean for it (each user's evidence, weighted by how much of it they
    have), shrunk by `k_pop` imaginary indifferent users so one enthusiast
    cannot define what everyone likes. Only data means go in, never a user's
    prior-blended taste, so the population never feeds on itself. The result
    lives on the same scale as a single user's data mean, which is what lets it
    serve as that user's prior: when the crowd moves, every thin taste moves
    with it by (1 - c) of the change. (Averaging the shrunk tastes c*bar instead
    put the prior on a far smaller scale than the evidence it anchors, and a
    campus-wide shift the crowd had already learned barely reached anyone's
    personal feed.) Computed by the nightly offline pass."""
    num: dict[str, float] = {}
    den: dict[str, float] = {}
    for tastes in users:
        for tag, (bar, c) in tastes._evidence.items():
            num[tag] = num.get(tag, 0.0) + c * bar
            den[tag] = den.get(tag, 0.0) + c
    return {tag: num[tag] / (den[tag] + k_pop) for tag in num}


# -- 2.5 score, 2.6 rank ------------------------------------------------------------------

Taste = Callable[[str], float]


def score(tags: Iterable[str], tastes: Taste, similarity: Similarity | None = None,
          knobs: Knobs = DEFAULT) -> float:
    """An event's score from the tastes of its tags (2.5).

    Tastes below `tau` are noise and dropped. The rest are taken strongest first, and
    each keeps only the share by which it differs from the tags already counted, so a
    synonym pair is not counted twice. Positives and negatives are combined apart
    with a p-norm, then score = S+ - lam * S-.
    """
    kept = [(t, tastes(t)) for t in set(tags)]
    kept = [(t, a) for t, a in kept if abs(a) >= knobs.tau]
    kept.sort(key=lambda ta: (-abs(ta[1]), ta[0]))
    pos = neg = 0.0
    counted: list[str] = []
    for t, a in kept:
        rho = 1.0 - max((similarity_of(similarity, t, u) for u in counted), default=0.0)
        counted.append(t)
        term = (rho * abs(a)) ** knobs.p
        if a > 0:
            pos += term
        else:
            neg += term
    return pos ** (1.0 / knobs.p) - knobs.lam * neg ** (1.0 / knobs.p)


def rank(events: Iterable[Mapping], tastes: Taste, similarity: Similarity | None = None,
         knobs: Knobs = DEFAULT, *, now: datetime | None = None,
         support: Mapping[int, float] | None = None) -> list[Mapping]:
    """The events in feed order (2.6): total score descending, then start time, then
    id. Each event is a mapping with `id`, `start_time` and `tags`. The total is the
    tag score plus, with `now`, the clock's bonus (`time_bonus`) and, with `support`
    ({event id: neighbour support}), the "people like you" bonus (`neighbour_bonus`);
    `components` is the same sum, part by part, for telling the user why. With no
    history every tag score is 0 and the clock alone orders the feed, soonest first.
    Excluding disliked events is the caller's job; it is a filter on the history,
    not a score."""
    return [e for _, e in rank_with_scores(events, tastes, similarity, knobs, now=now, support=support)]


def rank_with_scores(events: Iterable[Mapping], tastes: Taste, similarity: Similarity | None = None,
                     knobs: Knobs = DEFAULT, *, now: datetime | None = None,
                     support: Mapping[int, float] | None = None) -> list[tuple[float, Mapping]]:
    """`rank`, with each event's total score beside it: what `vary` weighs."""
    scored = []
    for e in events:
        parts = components(e["tags"], tastes, start_time=e.get("start_time"), now=now,
                           support=(support or {}).get(e["id"], 0.0), similarity=similarity, knobs=knobs)
        scored.append((total(parts), e))
    scored.sort(key=lambda se: (-se[0], se[1]["start_time"], se[1]["id"]))
    return scored


# -- the other two parts of a score: the clock and the neighbours ------------------------

def time_bonus(start_time: datetime | None, now: datetime | None, knobs: Knobs = DEFAULT) -> float:
    """The clock's share of a score, DESIGN.md's "small time term": `time_weight` for
    an event starting now, fading by e every `time_scale_days` days out. Small next
    to a real taste (a fifth of a strong one), so it decides among near-equals and
    keeps a soonest-first feed for a user with no tastes; it never puts tomorrow's
    yoga above next month's jazz night for someone who lives for jazz. Without it
    the clock only broke ties, and a strong match six weeks out sat above a decent
    one tomorrow. An event already under way counts as starting now."""
    if start_time is None or now is None or knobs.time_weight <= 0.0:
        return 0.0
    days = max(0.0, _days(now, start_time))
    return knobs.time_weight * math.exp(-days / knobs.time_scale_days)


def neighbour_bonus(support: float, knobs: Knobs = DEFAULT) -> float:
    """What "people with tastes like yours saved this" adds: `support` is the sum of
    the similarities of the user's neighbours (`neighbours`) who gave the event a
    positive outcome, and the bonus saturates at `neighbour_weight`, so three
    like-minded people are worth more than one and thirty are not worth ten times
    three. This is the one part of a score that reads other people's decisions
    about the same event, which is how the ranking notices a good event whose
    tags say nothing special."""
    if support <= 0.0 or knobs.neighbour_weight <= 0.0:
        return 0.0
    return knobs.neighbour_weight * (1.0 - math.exp(-support))


def components(tags: Iterable[str], tastes: Taste, *, start_time: datetime | None = None,
               now: datetime | None = None, support: float = 0.0,
               similarity: Similarity | None = None, knobs: Knobs = DEFAULT) -> dict[str, float]:
    """One event's score, part by part: `taste` (2.5, the tags), `time` (the clock)
    and `neighbours` (people like you). `total` adds them; the parts are what the
    feed shows the user when they ask why a card is there."""
    return {
        "taste": score(tags, tastes, similarity, knobs),
        "time": time_bonus(start_time, now, knobs),
        "neighbours": neighbour_bonus(support, knobs),
    }


def total(parts: Mapping[str, float]) -> float:
    return sum(parts.values())


def attribution(tags: Iterable[str], tastes: Taste, *, start_time: datetime | None = None,
                now: datetime | None = None, support: float = 0.0,
                similarity: Similarity | None = None, knobs: Knobs = DEFAULT) -> list[dict]:
    """An event's total score (`components`), split into the terms that make it, exactly:
    the values sum to `total(components(...))`, the number the feed sorts by. This is
    what the feed shows when a user asks why a card is there, so a reason is never a
    rule of thumb laid over the ranking; it is the ranking, term by term.

    One term per counted tag: {"part": "taste", "tag", "value", "own", "crowd",
    "evidence"}, `evidence` being how many outcomes' worth of the user's own history
    the tag rests on (`Tastes.weight`), so words can say how sure the term is. The tag
    part of a score is a p-norm, not a sum, so each tag gets its exact share of it: with
    x_i a tag's discounted taste and S = (sum x_i^p)^(1/p), S = sum x_i^p / S^(p-1), so
    x_i^p / S^(p-1) is tag i's part; the dislikes the same, times -lam. A taste is the
    user's own evidence (c * data mean) plus the crowd's prior ((1 - c) * prior), and its
    part splits between `own` and `crowd` in that proportion. Then {"part": "time"} (the
    clock) and {"part": "neighbours"} (people like you). Terms worth nothing are left out:
    a tag under the noise cut, a synonym the discount zeroed, an event far off.
    """
    kept = [(t, tastes(t)) for t in set(tags)]
    kept = [(t, a) for t, a in kept if abs(a) >= knobs.tau]
    kept.sort(key=lambda ta: (-abs(ta[1]), ta[0]))
    counted: list[str] = []
    likes: list[tuple[str, float, float]] = []
    dislikes: list[tuple[str, float, float]] = []
    for t, a in kept:
        rho = 1.0 - max((similarity_of(similarity, t, u) for u in counted), default=0.0)
        counted.append(t)
        (likes if a > 0 else dislikes).append((t, a, rho * abs(a)))
    p = knobs.p
    terms: list[dict] = []
    for group, sign in ((likes, 1.0), (dislikes, -knobs.lam)):
        norm = sum(x ** p for _, _, x in group) ** (1.0 / p)
        if norm <= _EPS:
            continue
        for t, a, x in group:
            value = sign * x ** p / norm ** (p - 1)
            if abs(value) <= _EPS:
                continue
            evidence = getattr(tastes, "evidence", None)
            bar, c = evidence(t) if evidence else (0.0, 0.0)
            own = value * (c * bar) / a
            weight = getattr(tastes, "weight", None)
            terms.append({"part": "taste", "tag": t, "value": value, "own": own, "crowd": value - own,
                          "evidence": weight(t) if weight else 0.0})
    for part, value in (("time", time_bonus(start_time, now, knobs)), ("neighbours", neighbour_bonus(support, knobs))):
        if value > _EPS:
            terms.append({"part": part, "value": value})
    return terms


# -- similarity from use (2.8, the co-occurrence half) and neighbours --------------------

def cooccurrence(bags: Iterable[Iterable[str]], min_count: int = 3, floor: float = 0.2,
                 smoothing: float = 2.0) -> dict[str, dict[str, float]]:
    """Which tags act alike on the events themselves: the cosine of two tags' event
    incidence, N_tt' / sqrt((N_t + s)(N_t' + s)), kept where it reaches `floor`, for
    tags seen on at least `min_count` events. The `smoothing` events damp pairs of
    rare tags, which would otherwise look identical after one shared event.

    This is the discount half of DESIGN.md 2.8 without the encoder: the classifier's
    synonyms (`ai`, `machine-learning`) and a category with its own keywords ride
    the same events, so they score high here and `score` counts them once. It is
    NOT used for inheritance (2.4): co-occurring is not meaning the same thing,
    and a tag the user has never met should borrow from the crowd, not from
    whatever happened to share its events. Meaning needs the encoder vectors,
    which are still to come. Nightly, over every stored event."""
    count: dict[str, int] = {}
    pairs: dict[tuple[str, str], int] = {}
    for bag in bags:
        tags = sorted(set(bag))
        for t in tags:
            count[t] = count.get(t, 0) + 1
        for i, t in enumerate(tags):
            for u in tags[i + 1:]:
                pairs[(t, u)] = pairs.get((t, u), 0) + 1
    sim: dict[str, dict[str, float]] = {}
    for (t, u), n in pairs.items():
        if count[t] < min_count or count[u] < min_count:
            continue
        m = n / math.sqrt((count[t] + smoothing) * (count[u] + smoothing))
        if m >= floor:
            sim.setdefault(t, {})[u] = m
            sim.setdefault(u, {})[t] = m
    return sim


def neighbours(tastes_by_user: Mapping[int, Tastes], k: int = 10,
               min_similarity: float = 0.1) -> dict[int, list[tuple[int, float]]]:
    """Who shares each user's tastes: the cosine between users' zero-prior tastes
    (confidence times data mean, so one heart is a short vector and a season of
    evidence a long one), the top `k` at or above `min_similarity`, strongest
    first. A user with no evidence has no neighbours and gets none. Computed by
    the nightly pass; the feed sums the similarities of the neighbours who saved
    each event into `neighbour_bonus`'s support. Dot products go through an
    index by tag, so the cost is the sum over tags of the square of how many
    users know the tag: fine for a campus, revisit past a few thousand users."""
    vectors: dict[int, dict[str, float]] = {}
    for uid, tastes in tastes_by_user.items():
        v = {tag: c * bar for tag, (bar, c) in tastes._evidence.items() if abs(c * bar) > _EPS}
        if v:
            vectors[uid] = v
    norms = {uid: math.sqrt(sum(x * x for x in v.values())) for uid, v in vectors.items()}
    by_tag: dict[str, list[int]] = {}
    for uid, v in vectors.items():
        for tag in v:
            by_tag.setdefault(tag, []).append(uid)
    out: dict[int, list[tuple[int, float]]] = {}
    for uid, v in vectors.items():
        dots: dict[int, float] = {}
        for tag, x in v.items():
            for other in by_tag[tag]:
                if other != uid:
                    dots[other] = dots.get(other, 0.0) + x * vectors[other][tag]
        scored = [(other, d / (norms[uid] * norms[other])) for other, d in dots.items()]
        scored = [(other, s) for other, s in scored if s >= min_similarity]
        scored.sort(key=lambda os: (-os[1], os[0]))
        out[uid] = scored[:k]
    return out


def explore_strength(totals: Totals, evidence: float = 10.0, floor: float = 0.2) -> float:
    """How much a user's feed should still explore, 1 (no history) down to `floor`.

    A new user's taste is mostly prior, so the top of their feed would be one
    note: whatever the crowd likes, or soonest-first. Variety there is not a
    nicety — it is how the system earns evidence across topics (the preference-
    elicitation half of the exploration idea in DESIGN.md). The need fades as
    evidence accumulates, linearly in the decayed evidence count (explicit
    outcomes plus the confidence-weighted implicit ones: a lurker who never
    presses a button still earns a personal feed from a few dozen looks, instead
    of the crowd's category shares forever), but never below `floor`: a feed that only ever serves what it already knows the user
    likes can never notice a taste that changed (the synthetic interest-shift
    scenario measured exactly that stall), so a trickle of variety stays on for
    everyone. At the floor, diversify looks two or three places down the list.
    """
    return max(floor, 1.0 - (totals.W + totals.Wi) / evidence)


def drivers(terms: Iterable[Mapping]) -> dict[str, float]:
    """What a card's score rests on, from its `attribution`: each taste term's tag with
    the size of its part (sign dropped). Two cards whose scores rest on the same tags,
    the same school, the same topic, are alike for `vary`; tags the ranker gives no
    weight do not count."""
    return {t["tag"]: abs(t["value"]) for t in terms if t.get("part") == "taste"}


def vary(events: list[Mapping], score: Callable[[Mapping], float],
         features: Callable[[Mapping], Mapping[str, float]], *, weight: float = DEFAULT.vary_weight, window: int = 6,
         decay: float = 0.7, lookahead: int = 20, depth: int = 40) -> list[Mapping]:
    """Variety by maximal marginal relevance: no facet is singled out.

    Walking the ranked list, each place goes to the candidate (among the next
    `lookahead`) with the highest score minus `weight` times its redundancy, and
    redundancy is how much it resembles the cards just placed: the sum, over the last
    `window`, of its similarity to each, the most recent counting most (`decay` per
    step back). Similarity compares what the two scores rest on (`features`, usually
    `drivers` of the card's attribution): sum of the smaller weights over sum of the
    larger, 1 when both rest on exactly the same tags, 0 when they share none. So the
    penalty grows the longer a run of alike cards goes on: a second card on the same
    school's taste costs a little, a fourth costs enough that a good card resting on
    something else wins, and how soon depends on how far ahead the favourite is. It
    is the score that decides what comes in, so a source or topic the user keeps
    turning down, scored low, is not pulled in. Only the first `depth` places are
    rearranged (the rest keep rank order); nothing is dropped.
    """
    events = list(events)
    if len(events) <= 1 or weight <= 0:
        return events
    reach = min(len(events), depth + lookahead + 1)
    scores = [score(e) for e in events[:reach]]
    feats = [dict(features(e)) for e in events[:reach]]

    memo: dict[tuple[int, int], float] = {}

    def similarity(i: int, j: int) -> float:
        pair = (i, j) if i < j else (j, i)
        hit = memo.get(pair)
        if hit is not None:
            return hit
        a, b = feats[i], feats[j]
        value = 0.0
        if a and b:
            smaller = sum(min(a[t], b[t]) for t in a.keys() & b.keys())
            larger = sum(max(a.get(t, 0.0), b.get(t, 0.0)) for t in a.keys() | b.keys())
            value = smaller / larger if larger > _EPS else 0.0
        memo[pair] = value
        return value

    remaining = list(range(len(events)))
    placed: list[int] = []
    while remaining and len(placed) < depth:
        recent = placed[-window:][::-1]
        pick = 0
        if recent:
            best = None
            for pos, i in enumerate(remaining[:lookahead + 1]):
                if i >= reach:
                    break
                redundancy = sum(decay ** age * similarity(i, j) for age, j in enumerate(recent))
                value = scores[i] - weight * redundancy
                if best is None or value > best + 1e-12:
                    best, pick = value, pos
        placed.append(remaining.pop(pick))
    return [events[i] for i in placed + remaining]

def diversify(events: list[Mapping], facet: Callable[[Mapping], str | None],
              strength: float, window: int = 3, lookahead: int = 12) -> list[Mapping]:
    """Spread facets (categories) through the top of a ranked list, greedily.

    No longer used by the feed: `vary`, which compares what the cards' scores rest on
    rather than one facet, replaced it on 2026-11-05 (decision 0007).

    Walk the ranked order; at each position prefer the highest-ranked remaining
    event whose facet has not appeared among the last `window` picks, looking at
    most `strength * lookahead` places down before giving up and taking the top
    one anyway. A light touch for users with evidence; a user with none at all
    gets `spread` instead, which allocates by the crowd's tastes. An event with
    facet None is never penalised (and never counts as a repeat), so a list with
    no facets comes back untouched. At strength 0 this is the identity; it never
    drops an event, only delays some.
    """
    depth = int(round(strength * lookahead))
    if depth <= 0 or len(events) <= 1:
        return list(events)
    remaining = list(events)
    picks: list[Mapping] = []
    recent: list[str] = []
    while remaining:
        chosen = 0
        for i, candidate in enumerate(remaining[: depth + 1]):
            f = facet(candidate)
            if f is None or f not in recent:
                chosen = i
                break
        picked = remaining.pop(chosen)
        picks.append(picked)
        f = facet(picked)
        if f is not None:
            recent.append(f)
            if len(recent) > window:
                recent.pop(0)
    return picks


def explore_slots(events: list[Mapping], facet: Callable[[Mapping], str | None],
                  every: int = 5, depth: int = 30,
                  crowd: Callable[[Mapping], float] | None = None,
                  known: Callable[[str], float] | None = None,
                  unknown_below: float = 0.3) -> list[Mapping]:
    """Reserve every `every`-th slot in the top `depth` for a newcomer. The slots
    alternate between two kinds. Something new: the best remaining event from
    the category the ranker knows LEAST about. `known` gives a facet's evidence
    confidence (0 to 1); only facets below `unknown_below` qualify, the least
    known one is chosen, and ties go to rank. Picking the least known, rather
    than the best scoring, is what makes this exploration: the best-scoring
    unknown category wins every slot otherwise, and a genuinely new interest
    (a taste that changed, say) can wait weeks for a turn. A category earns
    its way out of the slot with a few impressions, so each unknown one gets
    its turn and the slot retires once nothing is unknown. What the campus
    likes: with `crowd` (a score of an event under the crowd's tastes), the
    remaining event the crowd scores highest. DESIGN.md's exploration slot, in
    two flavours. A slot with no qualifying newcomer is left to the ranking.

    diversify spreads what is already near the top; this reaches past the score
    entirely, which is what lets a taste the ranker has no evidence for, or a
    taste that changed, get on screen at all. The crowd flavour is how a personal
    feed catches a campus-wide shift it has no evidence for yet, when the crowd's
    table has moved and the user's own stale evidence has not. The synthetic
    interest-shift scenario measured both needs. Facets None are never pulled up
    for novelty. Nothing is dropped, only delayed; the identity when every facet
    is already represented and no crowd scorer is given.
    """
    if every < 2 or len(events) <= every:
        return list(events)
    remaining = list(events)
    picks: list[Mapping] = []
    seen: set[str] = set()
    slots_used = 0
    while remaining:
        slot = len(picks)
        chosen = 0
        if slot < depth and (slot + 1) % every == 0:
            slots_used += 1
            if crowd is not None and slots_used % 2 == 0:
                chosen = max(range(len(remaining)), key=lambda i: crowd(remaining[i]))
            else:
                best_key = None
                for i, candidate in enumerate(remaining):
                    f = facet(candidate)
                    if f is None or f in seen:
                        continue
                    conf = known(f) if known is not None else 0.0
                    if conf >= unknown_below:
                        continue
                    key = (conf, i)  # least known first, then rank
                    if best_key is None or key < best_key:
                        best_key, chosen = key, i
                    if known is None:
                        break  # no evidence to compare: the first unseen facet, by rank
        picked = remaining.pop(chosen)
        picks.append(picked)
        f = facet(picked)
        if f is not None:
            seen.add(f)
    return picks


def spread(events: list[Mapping], facet: Callable[[Mapping], str | None],
           weight: Callable[[str], float] | None = None, floor: float = 0.08,
           temperature: float = 0.5) -> list[Mapping]:
    """The feed for someone with no evidence (a brand-new user, or the crowd
    ranking everyone starts on): slots go to categories in PROPORTION to how much
    the crowd likes them, each category contributing its own events in rank order.

    `weight(facet)` is the crowd's taste for the category: its slug's entry in
    the crowd table (so the mix moves only when the table does), or failing that
    the crowd's mean score over the category's events, on the ladder scale
    (interested +1, ignored 0, disliked -2), negatives included. A category's share is
    exp(score / temperature), the Boltzmann rule, so shares are continuous and
    absolute: a topic the crowd dislikes less than before gains share before
    the crowd likes it at all, and the mapping does not depend on which other
    categories happen to be present. The default temperature, half a ladder
    step, gives a category the crowd is interested in about seven times the
    slots of one it ignores, and one it dislikes falls to the floor. Every
    category with events present keeps at least `floor` of the top share, so
    breadth survives however cold the crowd is on a topic. Without `weight` every category gets an equal share.
    Smooth weighted round robin (each step every category earns its weight,
    the richest spends the total), so the mix is steady along the list, not
    front-loaded.

    Proportional rather than capped: as the crowd's taste for a topic rises
    across offline passes, its share of the shared feed rises with it at every
    pass, instead of jumping from one slot to a quota the day its score
    overtakes a neighbour's. Events with facet None keep their rank positions.
    O(n * categories).
    """
    queues: dict[str, list[Mapping]] = {}
    slots: list[str | None] = []
    for e in events:
        f = facet(e)
        slots.append(f)
        if f is not None:
            queues.setdefault(f, []).append(e)
    if len(queues) <= 1:
        return list(events)
    if weight is None:
        weights = {f: 1.0 for f in queues}
    else:
        hi = max(weight(f) for f in queues)
        shares = {f: math.exp((weight(f) - hi) / temperature) for f in queues}  # the top share is 1
        weights = {f: max(floor, s) for f, s in shares.items()}
    credit = {f: 0.0 for f in queues}
    total = sum(weights.values())
    out: list[Mapping] = []
    unfaceted = [e for e in events if facet(e) is None]
    u = 0
    for slot_facet in slots:
        if slot_facet is None:
            out.append(unfaceted[u])
            u += 1
            continue
        live = [f for f in queues if queues[f]]
        for f in live:
            credit[f] += weights[f]
        chosen = max(live, key=lambda f: (credit[f], -len(out)))
        credit[chosen] -= sum(weights[f] for f in live)
        out.append(queues[chosen].pop(0))
    return out
