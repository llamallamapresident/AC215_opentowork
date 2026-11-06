"""The synthetic corpus: events whose tags are correlated the way real ones are.

The point of the structure here is to make the attribution problem REAL. If
every tag appeared independently, crediting the right tag for a click would be
easy and the simulation would flatter the recommender. Three deliberate
confounds, each mirroring the production data:

- Multicollinearity inside a topic: `ai`, `machine-learning`, `tech-talk` ride
  on the same events, like synonyms from the classifier's open keyword set. A
  per-tag model cannot tell which of them earned the click; the diagonal rule
  and (later) the similarity discount are what keep that from double-counting.
- Confounders across topics: `free-food` leans social/career but shows up
  everywhere; `evening` leans arts/social and `weekend` leans wellness, through
  WHEN those events happen (the tags themselves come from the clock, as the real
  rule tags do, so a 10 am event is never tagged evening). A model that credits
  `free-food` for a career-grinder's clicks is the failure mode this structure
  lets the eval detect.
- A per-event quality scalar: some events are simply better run, a common cause
  of engagement across ALL users that is correlated with nothing in the tag
  bag. It inflates every tag on a good event a little, one more reason per-tag
  evidence needs shrinkage.

The bag is FLAT (taxonomy-ish slugs and open keywords together), exactly what
the ranking scores on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .seeds import rng as seeded

# topic -> (category slug, keyword cluster). The cluster members co-occur
# heavily (synonym-level correlation); categories are the taxonomy-ish layer.
TOPICS: dict[str, tuple[str, list[str]]] = {
    "tech":     ("tech",     ["ai", "machine-learning", "tech-talk", "robotics", "data-science", "startup"]),
    "career":   ("career",   ["career-fair", "networking", "consulting", "resume", "recruiting", "startup"]),
    "arts":     ("arts",     ["jazz", "concert", "poetry", "theater", "gallery", "film"]),
    "academic": ("academic", ["research", "seminar", "lecture", "colloquium", "ai", "policy"]),
    "social":   ("social",   ["mixer", "board-games", "trivia", "party", "cultural"]),
    "wellness": ("wellness", ["yoga", "hiking", "outdoors", "meditation", "climbing", "running"]),
}

# General tags and their probability GIVEN the topic (the confounders).
GENERAL = {
    "free-food":             {"social": 0.65, "career": 0.5, "tech": 0.35, "academic": 0.3, "arts": 0.15, "wellness": 0.1},
    "virtual":               {"academic": 0.3, "tech": 0.25, "career": 0.2, "arts": 0.05, "social": 0.03, "wellness": 0.05},
    "registration-required": {"career": 0.55, "wellness": 0.3, "tech": 0.25, "academic": 0.2, "social": 0.15, "arts": 0.15},
}

# When a topic's events happen: the share in the evening (5 pm on) and at the
# weekend. The `evening` and `weekend` tags follow from the start time.
EVENING_SHARE = {"arts": 0.7, "social": 0.65, "tech": 0.35, "career": 0.25, "academic": 0.2, "wellness": 0.25}
WEEKEND_SHARE = {"wellness": 0.6, "social": 0.35, "arts": 0.3, "tech": 0.1, "career": 0.1, "academic": 0.05}

CATEGORIES: frozenset[str] = frozenset(cat for cat, _ in TOPICS.values())
KEYWORDS: frozenset[str] = frozenset(kw for _, kws in TOPICS.values() for kw in kws)
ALL_TAGS: tuple[str, ...] = tuple(sorted(CATEGORIES | KEYWORDS | set(GENERAL) | {"evening", "weekend"}))


@dataclass
class Event:
    id: int
    topic: str
    start: datetime
    bag: list[str]          # the flat tag bag the ranking scores on
    quality: float          # lurking common cause of engagement, not in the bag
    published: int = 0      # the day its listing appeared: in the feed from then on
    source: str = "synthetic"
    title: str = field(default="")

    def as_rankable(self) -> dict:
        return {"id": self.id, "start_time": self.start, "tags": self.bag}


# Topics are not uniform on a real campus: career and academic dominate.
TOPIC_WEIGHTS = {"tech": 1.1, "career": 1.3, "arts": 0.9, "academic": 1.3, "social": 1.0, "wellness": 0.8}
T0 = datetime(2026, 11, 2, tzinfo=timezone.utc)


def _event(rng, eid: int, topic: str, start_day: int, span: int, t0: datetime,
           lead: tuple[int, int]) -> Event:
    """One event of `topic` starting near `start_day`, its bag, clock and listing day."""
    category, cluster = TOPICS[topic]
    topics = list(TOPICS)
    # 2-4 keywords from the cluster: this is the multicollinearity. A small
    # chance of one stray keyword from another topic keeps the clusters from
    # being perfectly separable (real classifiers stray too).
    kws = rng.sample(cluster, k=min(rng.randint(2, 4), len(cluster)))
    if rng.random() < 0.12:
        other = rng.choice([t for t in topics if t != topic])
        kws.append(rng.choice(TOPICS[other][1]))
    bag = [category] + sorted(set(kws))
    for tag, given in GENERAL.items():
        if rng.random() < given[topic]:
            bag.append(tag)
    # When it happens, by topic: the clock is drawn to the topic's habits, then
    # the evening and weekend tags follow from the clock alone, the way the real
    # rule tags do, so the confounding is real and never contradicts the time.
    want_weekend = rng.random() < WEEKEND_SHARE[topic]
    day = start_day
    for delta in range(7):
        cands = [c for c in (day + delta, day - delta) if 0 <= c < span
                 and ((t0 + timedelta(days=c)).weekday() >= 5) == want_weekend]
        if cands:
            day = cands[0]
            break
    if rng.random() < EVENING_SHARE[topic]:
        hour = rng.choices(range(17, 22), weights=[3, 4, 4, 3, 2])[0]
    else:
        hour = rng.choices(range(9, 17), weights=[1, 1, 2, 2, 2, 2, 3, 3])[0]
    start = t0 + timedelta(days=day, hours=hour, minutes=rng.choice((0, 30)))
    if hour >= 17:
        bag.append("evening")
    if start.weekday() >= 5:
        bag.append("weekend")
    event = Event(
        id=eid, topic=topic, start=start, bag=bag,
        quality=rng.gauss(0.0, 0.35),
        published=day - rng.randint(*lead),
        title=f"{topic}-{eid}",
    )
    return event


AGGREGATOR_SHARE = 0.25   # of every topic's events are listed by the campus-wide aggregator


def organizer(seed: int, eid: int, topic: str) -> str:
    """Who lists the event, as the backend's bag carries it (`source:<id>`): one of the
    topic's two organizers, the first the bigger, or the campus-wide aggregator (a
    Gazette) for about a quarter of all events. The simulated users' tastes ignore the
    organizer entirely, so whatever taste the ranker learns for one is a by-product of
    the topics it lists: the confound the variety pass and the reasons must cope with.
    Drawn from its own stream, so the rest of the calendar is the same with or without it."""
    rng = seeded(seed, "organizer", eid)
    if rng.random() < AGGREGATOR_SHARE:
        return "gazette"
    return f"{topic}-{'a' if rng.random() < 0.6 else 'b'}"


def corpus(n: int, days: int, seed: int, t0: datetime | None = None, horizon: int = 21,
           lead: tuple[int, int] = (7, 21)) -> list[Event]:
    """`n` events whose start days are spread over `days + horizon` days from `t0`,
    each published `lead` days (uniform in the range) before it starts, so the feed
    always has a few weeks of upcoming events in front of it and new ones keep
    arriving every day, the way the extractor's daily run keeps the real feed
    stocked. A static corpus (the first draft) drained as the clock passed its
    events and users decided on the best of them, and every policy's hit rate
    sank together over the run, the oracle's included."""
    rng = seeded(seed, "corpus")
    t0 = t0 or T0
    topics = list(TOPICS)
    span = days + horizon
    events: list[Event] = []
    for i in range(n):
        start_day = rng.randrange(span)
        topic = rng.choices(topics, weights=[TOPIC_WEIGHTS[t] for t in topics])[0]
        events.append(_listed(_event(rng, i + 1, topic, start_day, span, t0, lead), seed))
    return events


def _listed(event: Event, seed: int) -> Event:
    """The event with its organizer, in the bag as the backend has it."""
    event.source = organizer(seed, event.id, event.topic)
    event.bag.append("source:" + event.source)
    return event


def season_extras(n: int, days: int, seed: int, topic: str, from_day: int, supply: float,
                  t0: datetime | None = None, horizon: int = 21,
                  lead: tuple[int, int] = (7, 21)) -> list[Event]:
    """The extra events a campus organizes once it takes up `topic`: from `from_day`
    on, that topic is listed at `supply` times its usual rate, on top of the base
    calendar of `corpus(n, ...)`. Without them the smallest scene could not supply
    a feed for the majority that just took it up, and no ranking could recover.

    Every extra is listed on or after `from_day`, from its own random stream, so
    the calendar before the shift is exactly the calendar of a run with no shift:
    nothing about the shift exists until it happens. (A first draft boosted the
    topic's share of every event starting after the shift, many of them listed
    weeks before it, and that reshuffled the whole calendar from day 0.)"""
    if supply <= 1.0 or from_day >= days:
        return []
    rng = seeded(seed, "season", topic, from_day)
    t0 = t0 or T0
    span = days + horizon
    usual_per_day = n * TOPIC_WEIGHTS[topic] / sum(TOPIC_WEIGHTS.values()) / span
    count = round((supply - 1.0) * usual_per_day * (days - from_day))
    extras = []
    for j in range(count):
        listed = rng.randrange(from_day, days)
        e = _event(rng, n + j + 1, topic, listed + rng.randint(*lead), span, t0, lead)
        e.published = max(from_day, e.published)  # the weekend nudge may move it a few days earlier
        extras.append(_listed(e, seed))
    return extras
