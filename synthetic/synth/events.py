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
  everywhere; `evening` leans arts/social; `weekend` leans wellness/outdoors.
  A model that credits `free-food` for a career-grinder's clicks is the failure
  mode this structure lets the eval detect.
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
    "evening":               {"arts": 0.7, "social": 0.65, "tech": 0.35, "career": 0.25, "academic": 0.2, "wellness": 0.25},
    "weekend":               {"wellness": 0.6, "social": 0.35, "arts": 0.3, "tech": 0.1, "career": 0.1, "academic": 0.05},
    "virtual":               {"academic": 0.3, "tech": 0.25, "career": 0.2, "arts": 0.05, "social": 0.03, "wellness": 0.05},
    "registration-required": {"career": 0.55, "wellness": 0.3, "tech": 0.25, "academic": 0.2, "social": 0.15, "arts": 0.15},
}

ALL_TAGS: tuple[str, ...] = tuple(sorted(
    {cat for cat, _ in TOPICS.values()}
    | {kw for _, kws in TOPICS.values() for kw in kws}
    | set(GENERAL)
))


@dataclass
class Event:
    id: int
    topic: str
    start: datetime
    bag: list[str]          # the flat tag bag the ranking scores on
    quality: float          # lurking common cause of engagement, not in the bag
    source: str = "synthetic"
    title: str = field(default="")

    def as_rankable(self) -> dict:
        return {"id": self.id, "start_time": self.start, "tags": self.bag}


def corpus(n: int, days: int, seed: int, t0: datetime | None = None,
           horizon: int = 7) -> list[Event]:
    """`n` events spread over `days + horizon` days from `t0` (the extra horizon
    keeps the feed's tail populated on the simulation's last days)."""
    rng = seeded(seed, "corpus")
    t0 = t0 or datetime(2026, 11, 2, tzinfo=timezone.utc)
    topics = list(TOPICS)
    # Topics are not uniform on a real campus: career and academic dominate.
    weights = {"tech": 1.1, "career": 1.3, "arts": 0.9, "academic": 1.3, "social": 1.0, "wellness": 0.8}
    events: list[Event] = []
    for i in range(n):
        topic = rng.choices(topics, weights=[weights[t] for t in topics])[0]
        category, cluster = TOPICS[topic]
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
        day = rng.randrange(days + horizon)
        hour = rng.choices(range(9, 22), weights=[1, 1, 2, 2, 2, 2, 3, 3, 4, 4, 3, 2, 1])[0]
        # Tags must match the clock the way the real rule tags do.
        start = t0 + timedelta(days=day, hours=hour, minutes=rng.choice((0, 30)))
        if hour >= 17 and "evening" not in bag:
            if rng.random() < 0.6:
                bag.append("evening")
        if start.weekday() >= 5 and "weekend" not in bag:
            bag.append("weekend")
        events.append(Event(
            id=i + 1, topic=topic, start=start, bag=bag,
            quality=rng.gauss(0.0, 0.35),
            title=f"{topic}-{i + 1}",
        ))
    return events
