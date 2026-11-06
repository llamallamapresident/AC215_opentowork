"""The synthetic population: who they are, how they differ, how they change.

Inter-user heterogeneity (1.205's term): each user is an archetype's taste
vector plus personal noise, and a bundle of BEHAVIOURAL traits that confound
the signals on purpose:

- read_speed: a slow reader dwells long on everything, so raw dwell means
  nothing until it is read relative to the person (the per-user centring's job);
- explicitness: lurkers feel as strongly but rarely press anything, so their
  taste must come from implicit signals alone;
- dislike_propensity: many users never press Not for me, the positive-only
  bias the engagement signals exist to fix;
- flit_pref: swipers vs scanners, because the two surfaces produce different
  signal mixes and different position bias;
- leave_open_prob: some sessions end with a card abandoned on screen for up to
  two hours, the dwell outlier the caps must absorb.

Intra-user heterogeneity: tastes DRIFT a little every day (interests wander),
and a fixed fraction of users undergoes an interest SHIFT mid-simulation (new
semester, new hobby): their old favourite topic fades and a new one takes over.
The 21-day decay and the bounded shrinkage are what let the recommender follow;
the simulation measures how fast. Trajectories are precomputed per user from a
dedicated RNG so every ranking policy sees the identical population.
"""
from __future__ import annotations

from dataclasses import dataclass

from .events import CATEGORIES, KEYWORDS, TOPICS
from .seeds import rng as seeded

# Archetype taste vectors over the flat tag vocabulary. Positive and negative
# entries both matter: a dislike signal is only informative if someone has them.
ARCHETYPES: dict[str, dict[str, float]] = {
    "career-grinder": {
        "career": 1.5, "career-fair": 1.2, "networking": 1.0, "consulting": 0.9,
        "recruiting": 0.9, "resume": 0.6, "startup": 0.5, "free-food": 0.3,
        "arts": -0.6, "poetry": -0.5, "yoga": -0.6, "meditation": -0.5,
    },
    "arts-goer": {
        "arts": 1.5, "jazz": 1.3, "concert": 1.1, "theater": 0.9, "poetry": 0.8,
        "gallery": 0.7, "film": 0.7, "evening": 0.4,
        "career": -0.8, "career-fair": -0.9, "recruiting": -0.6, "consulting": -0.5,
    },
    "free-food-social": {
        "social": 1.3, "free-food": 1.5, "mixer": 1.0, "board-games": 0.8,
        "trivia": 0.8, "party": 0.9, "cultural": 0.6, "evening": 0.3,
        "registration-required": -0.5, "lecture": -0.4, "colloquium": -0.4,
    },
    "academic": {
        "academic": 1.4, "research": 1.2, "seminar": 1.0, "lecture": 0.9,
        "colloquium": 0.9, "policy": 0.6, "ai": 0.5, "virtual": 0.2,
        "party": -0.6, "mixer": -0.4, "trivia": -0.3,
    },
    "wellness-outdoors": {
        "wellness": 1.4, "hiking": 1.3, "outdoors": 1.3, "yoga": 1.0,
        "climbing": 0.9, "running": 0.8, "meditation": 0.7, "weekend": 0.5,
        "tech": -0.5, "data-science": -0.4, "virtual": -0.6,
    },
    "tech-head": {
        "tech": 1.4, "ai": 1.3, "machine-learning": 1.2, "tech-talk": 1.0,
        "robotics": 0.9, "data-science": 0.9, "startup": 0.7, "research": 0.4,
        "arts": -0.4, "theater": -0.3, "poetry": -0.4,
    },
    # The generalist keeps every policy honest: mild broad tastes, nothing to
    # latch onto, personalization should not hallucinate a persona for them.
    "generalist": {
        "social": 0.4, "arts": 0.35, "tech": 0.35, "academic": 0.3,
        "wellness": 0.3, "free-food": 0.4, "evening": 0.2,
    },
}

# What EVERYONE shares, scene aside (each entry gets per-user noise): free food
# and evening slots suit almost any student; sign-up paperwork and virtual-only
# events put almost anyone off a little. This is the population mean mu that the
# hierarchical-Bayes view shrinks individuals toward. Without it the opposed
# archetype vectors cancel per tag and the crowd baseline degenerates to
# chronological — a knife-edge case no real campus sits on.
SHARED: dict[str, float] = {
    "free-food": 0.5, "evening": 0.3, "weekend": 0.2,
    "registration-required": -0.4, "virtual": -0.3,
}

# Scenes skew, they do not split evenly: career pressure and free dinners are
# campus-wide, the niche scenes are small. Drawn per user (seeded), so sizes
# are proportions, not quotas. The skew is the other half of what makes the
# population baseline mean something for the crowd's plurality.
ARCHETYPE_WEIGHTS: dict[str, float] = {
    "career-grinder": 1.6, "free-food-social": 1.5, "generalist": 1.3,
    "academic": 1.2, "tech-head": 1.0, "arts-goer": 0.8, "wellness-outdoors": 0.6,
}

SHIFT_FRACTION = 0.6   # of users undergo the mid-sim interest shift (a campus-wide season)
# Most of the campus, not exactly half: a crowd ranking serves the crowd's MEAN
# taste, so it can only follow a shift that becomes the majority's.
# The season's topic is the smallest scene, so the crowd ranking underserves it
# until the next offline pass recomputes the table with a third of the campus
# now into it: the drop-then-step shape the adaptation chart is there to show.
SEASON_TOPIC = "wellness"
DAILY_DRIFT = 0.015    # sd of the per-tag random walk, per day


def shift_day_for(days: int) -> int:
    """One fixed shift day makes time-to-adapt measurable; the corpus's seasonal
    supply (simulate.SEASON_SUPPLY) starts the same day."""
    return min(10, days // 2)


@dataclass
class SynthUser:
    id: int
    archetype: str
    traits: dict
    taste_by_day: list[dict[str, float]]
    shift_day: int | None
    new_topic: str | None
    old_topic: str

    def taste(self, day: int) -> dict[str, float]:
        return self.taste_by_day[min(day, len(self.taste_by_day) - 1)]


def population(n: int, days: int, seed: int,
               shift_fraction: float = SHIFT_FRACTION) -> list[SynthUser]:
    """`shift_fraction=0` is the no-shift scenario: the SAME users (the RNG draws
    stay aligned), none of whom undergoes the mid-sim interest shift, so the
    learning story can be read without the shift's discontinuity on top."""
    users = []
    names = list(ARCHETYPES)
    shift_day = shift_day_for(days)
    # The shift is seasonal, not private: the users who shift mostly pick up the
    # SAME new topic (career-fair season, election week), the way a campus moves.
    # That is what gives the crowd's offline pass something to notice; a scatter
    # of private shifts would barely move the crowd table. A shifter already into
    # the season's topic takes a random other one instead.
    season_topic = SEASON_TOPIC
    for uid in range(1, n + 1):
        rng = seeded(seed, "user", uid)  # population RNG: shared by every policy
        archetype = rng.choices(names, weights=[ARCHETYPE_WEIGHTS[a] for a in names])[0]
        taste = dict(ARCHETYPES[archetype])
        for tag in list(taste):
            taste[tag] += rng.gauss(0, 0.25)
        # The universal layer, on top of the scene: shared mean, personal noise.
        for tag, mean in SHARED.items():
            taste[tag] = taste.get(tag, 0.0) + mean + rng.gauss(0, 0.15)
        old_topic = max(TOPICS, key=lambda t: taste.get(TOPICS[t][0], 0.0))
        shifts = rng.random() < shift_fraction
        # Everything about the shift draws from its own stream, never from `rng`, so
        # a user is the same person up to the shift day whether or not the scenario
        # shifts: the before-picture of the adaptation chart is exactly the learning
        # run's, and no effect of the shift can show before it happens.
        shift_rng = seeded(seed, "shift", uid)
        new_topic = None
        if shifts:
            fresh = [t for t in TOPICS if taste.get(TOPICS[t][0], 0.0) <= 0.3]
            new_topic = season_topic if season_topic in fresh else shift_rng.choice(fresh)
        traits = {
            # swiper or scanner: P(a session happens on the deck deck)
            "flit_pref": rng.betavariate(2, 2),
            # slow readers dwell long on everything (lognormal, median 1)
            "read_speed": rng.lognormvariate(0, 0.4),
            "sessions_per_week": max(1, min(7, round(rng.gauss(4, 1.5)))),
            "cards_per_session": max(5, round(rng.gauss(14, 4))),
            # lurkers act implicitly only; a quarter of the cards a user truly likes
            # get a press (mean appetite 0.25, many near zero). The earlier 0.4 mean,
            # with decided cards shown again and again, had half of all shown pairs
            # ending in a like, far above any real feed.
            "explicitness": rng.betavariate(2, 6),
            # a quarter of users basically never press Not for me
            "dislike_propensity": 0.0 if rng.random() < 0.25 else rng.betavariate(1.5, 4),
            "leave_open_prob": rng.betavariate(1, 12),
        }
        # Precompute the whole taste trajectory: identical across policies.
        by_day: list[dict[str, float]] = []
        current = dict(taste)
        for day in range(days + 1):
            if shifts and day == shift_day:
                # A distribution around the new taste, never one value for everyone:
                # how much a person takes to the season differs (strength), and so
                # does which parts of it they take to (per-tag noise: a convert to
                # the outdoors scene may love hiking and never try yoga). The same
                # per-user noise the archetype vectors carry, applied to the shift.
                cat, cluster = TOPICS[new_topic]
                strength = min(2.0, max(0.6, shift_rng.gauss(1.3, 0.35)))
                for tag in [cat] + cluster:
                    current[tag] = current.get(tag, 0.0) + strength + shift_rng.gauss(0, 0.4)
                # The old scene does not fade to neutral, it starts to grate
                # (new semester, over it): clearly negative for most, mildly for
                # some, so the ranker gets passes and Not-for-me swipes on what it
                # keeps showing and has a reason to move. A merely-neutral old
                # taste would still be clicked on.
                old_cat, old_cluster = TOPICS[old_topic]
                grating = min(-0.3, shift_rng.gauss(-0.8, 0.3))
                for tag in [old_cat] + old_cluster:
                    if tag in current and current[tag] > 0:
                        current[tag] = grating + shift_rng.gauss(0, 0.2)
            for tag in list(current):
                current[tag] += rng.gauss(0, DAILY_DRIFT)
            by_day.append(dict(current))
        users.append(SynthUser(
            id=uid, archetype=archetype, traits=traits, taste_by_day=by_day,
            shift_day=shift_day if shifts else None,
            new_topic=new_topic, old_topic=old_topic,
        ))
    return users


def affinity(user: SynthUser, event, day: int, seed: int, *, systematic_only: bool = False) -> float:
    """The user's true leaning toward this event today: the category tastes, the
    MEAN taste over the event's keywords, the general tags, plus the event's
    quality, plus a per-(user, event) idiosyncratic term that is FIXED across days
    and policies (the same card feels the same whichever ranking showed it). The
    keywords average rather than add because they are facets of one topic: an
    event tagged ai, machine-learning and tech-talk is one talk, not three times
    the talk, and a plain sum (the first draft) made the users themselves reward
    tag count, the very thing the ranking's diagonal rule and discount refuse to
    do. The oracle policy ranks by the systematic part only: the ceiling is
    knowing someone's expected utility, not their dice."""
    taste = user.taste(day)
    kws = [t for t in event.bag if t in KEYWORDS]
    a = event.quality
    a += sum(taste.get(t, 0.0) for t in event.bag if t in CATEGORIES)
    a += sum(taste.get(t, 0.0) for t in kws) / len(kws) if kws else 0.0
    a += sum(taste.get(t, 0.0) for t in event.bag if t not in CATEGORIES and t not in KEYWORDS)
    if systematic_only:
        return a
    eps = seeded(seed, "eps", user.id, event.id).gauss(0, 0.35)
    return a + eps
