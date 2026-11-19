"""The written profile: who a user is to Yardbird, in words.

Every user has numbers, the taste totals Pecking Order ranks with (app/ranking.py), and
this: a short, deterministic text built from those numbers and the profile's picks. It
is the only profile text the assistant's model sees (app/assistant.py), and the profile
page shows the same text (GET /me/taste `summary`), so what the model is told about a
person is what the person can read. Cheap enough to build on every request: no model
call, nothing a user typed, never the titles of their saves.

    describe(conn, user_id) -> Persona   the text; the retrieval query (positive content
                                         only, because embeddings have no negation); the
                                         tastes as TasteTerms (likes, passes, the crowd's
                                         favourites); the stated picks; activity counts
    taste_profile(conn, user_id)         the same as GET /me/taste's TasteProfile

The text is labelled lines, each present only when it has something to say:

    Who: a grad student.
    Interested in: Arts & Culture, especially Film; Lecture (Academic).
    Prefers: evening events, in-person events, family-friendly events.
    Organizers they like: Harvard SEAS.
    Wants less of: career fair events, Harvard Business School events.
    From their activity, leans toward: Harvard SEAS events, events about robotics, exhibition events (though they asked for fewer).
    Usually passes on: career fair events, online events.
    Friends: 2 friends have upcoming plans.
    Activity: hearted, saved or turned down 14 events in the last 6 weeks; 3 upcoming events saved.

Every tag reads the way the feed's reasons word it (ranking.attribute_words), so the
profile page, the deck and the assistant say "online events" and "events for grad
students" alike. The learned lines come from what the user did alone
(TasteState.revealed), each taste the user's own part of it (no crowd prior), and only
past the certainty the feed's own reasons need: "leans toward" as much history as "You
like" (ranking.SURE_LIKE), "usually passes on" as many Not for me's and real passes as
"You often pass on" (SURE_OFTEN, ranking.Habits): a glance is not a habit. A learned
taste that goes against a pick says so, so the model and the reader see the tension.
The TasteTerms of GET /me/taste come from the tastes the feed ranks by, picks included,
each saying where it mostly comes from, at the size a score counts it (a general tag or a
format at its weight, ranking.modifier_weights): the profile page draws its bars from them,
and "Online" drawn as long as "Academic" while it moved a card a fifth as much told the
student the wrong thing (review2 P6).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from recommender import pecking

from . import db, ranking

# Hashed with the text, so a stored hash says which wording produced it. Bump it when
# the wording changes. 4: lists order by a tag's share in a score and name synonyms once.
# 5: every tag in the reasons' words ("Who: a grad student", "Prefers: evening events",
# "online events"), a learned taste against a pick marked, "usually passes on" only on
# Not for me's and real passes, the newcomer and Activity lines in plain words.
# 6: aggregator sources (the Gazette) left out, tastes weighted as the score weighs them.
PERSONA_VERSION = 6
TEXT_LIMIT = 900    # GET /me/taste `summary` (TasteProfile in contracts/openapi.yaml)
QUERY_LIMIT = 300   # what the daily picks embed for their question channel (app/assistant.py)
NEW_USER_TEXT = "New to Yardbird: hasn't picked any interests or reacted to any events yet."

LEARNED_LIKES = 6        # the text's "leans toward" line
LEARNED_PASSES = 4       # its "usually passes on" line
TASTE_LIKES = 8          # GET /me/taste likes
TASTE_PASSES = 5         # GET /me/taste passes
TASTE_CROWD = 5          # GET /me/taste crowd
ACTIVITY_DAYS = 42       # "decisions in the last 6 weeks"
# The general tags a "Who:" line names: the audience tags that say who a person is, the
# questionnaire's "I'm a…" choices (frontend/src/profile.js AUDIENCE), each as one person
# ("Who: a grad student", not "Grad students": it is one answer about one student). Every
# other picked general tag says what kind of event they want and goes under "Prefers:",
# including the rest of the taxonomy's audience group: families-kids is who an event
# suits, so a picker of it reads "Prefers: family-friendly events", never "Who: Families & kids".
WHO_WORDS = {"undergrads": "an undergrad", "grad-students": "a grad student",
             "faculty-staff": "faculty or staff", "alumni": "an alum"}
WHO_TAGS = tuple(WHO_WORDS)
# How "Prefers:" words a general tag where the reasons' phrase (ranking.attribute_words)
# would not read well about a preference.
PREFERS_WORDS = {"families-kids": "family-friendly events"}
# A learned taste that goes against the profile's picks, as a note after it.
AGAINST_LESS = " (though they asked for fewer)"
AGAINST_MORE = " (though they asked for more)"
# Strength dots, as the deck's "why" sheet draws them (frontend whyDots): a term's share
# of the strongest one in its list.
STRENGTH_STEPS = ((0.67, 3), (0.34, 2))

SAVED_SQL = f"""
SELECT count(*) AS n FROM rsvps r JOIN events_effective e ON e.id = r.event_id
WHERE r.user_id = %(user_id)s AND r.status IN ('going', 'interested') AND {db.UPCOMING} AND NOT e.hidden
"""
# Friends with at least one plan the user can see: a Going on an upcoming, visible event.
FRIENDS_WITH_PLANS_SQL = f"""
SELECT count(DISTINCT r.user_id) AS n FROM rsvps r JOIN events_effective e ON e.id = r.event_id
WHERE r.user_id = ANY(%(friends)s) AND r.status = 'going' AND {db.UPCOMING} AND {db.VISIBLE}
"""


@dataclass
class Persona:
    text: str           # the written profile: short labelled lines, at most TEXT_LIMIT characters
    query: str          # positive content only, for retrieval; "" when there is none
    hash: str           # sha256(text + PERSONA_VERSION): diagnostics only, never a cache key
    likes: list[dict] = field(default_factory=list)    # TasteTerm dicts (openapi.yaml), strongest first
    passes: list[dict] = field(default_factory=list)   # TasteTerm dicts, strongest first
    crowd: list[dict] = field(default_factory=list)    # TasteTerm dicts with origin "crowd"
    stated: dict = field(default_factory=dict)         # the profile's picks (contracts/profile.schema.json)
    personalized: bool = False                         # as ranking.personalized
    activity: dict = field(default_factory=lambda: {"decisions": 0, "saved": 0})


def describe(conn, user_id: int, now: datetime | None = None) -> Persona:
    """The user's written profile, as of `now` (the moment the learned tastes are decayed to)."""
    state = ranking.taste_state(conn, user_id, now)
    now = state.now
    # Only the pick lists: a profile stored before the free-text fields were retired may
    # still hold them, and words a user typed never reach the model.
    stated = {name: list(state.profile[name])
              for name in ranking.PROFILE_PICK_FIELDS + ranking.PROFILE_LESS_FIELDS if name in state.profile}
    index = db.tag_index(conn)
    tastes = state.tastes.known()
    learned = state.revealed.known()
    pop = {tag: taste for tag, taste in state.population.items()
           if taste >= state.tastes.knobs.tau and ranking.in_vocabulary(tag)}
    labels = ranking.attribute_labels(conn, set(tastes) | set(learned) | set(pop))
    lists = _Lists(ranking.modifier_weights(index), ranking.similarity(conn), labels)

    likes, passes = _taste_terms(state, tastes, index, labels, lists)
    crowd = _crowd_terms(pop, index, labels, lists)
    learned_likes, learned_passes = _learned(state, learned, lists, ranking.habits(conn, user_id, now))
    friends = db.friend_ids(conn, user_id)
    activity = {
        "decisions": ranking.decisions_since(conn, user_id, now - timedelta(days=ACTIVITY_DAYS)),
        "saved": conn.execute(SAVED_SQL, {"user_id": user_id}).fetchone()["n"],
    }
    planning = conn.execute(FRIENDS_WITH_PLANS_SQL, {"friends": friends}).fetchone()["n"] if friends else 0

    more, less = ranking.profile_bag(state.profile), ranking.profile_bag(state.profile, less=True)
    text = _text(stated, index,
                 [ranking.attribute_words(*_words(t, labels), slug=t) + (AGAINST_LESS if t in less else "")
                  for t in learned_likes],
                 [ranking.attribute_words(*_words(t, labels), slug=t) + (AGAINST_MORE if t in more else "")
                  for t in learned_passes], planning, activity)
    positive = _picked_labels(stated, ranking.PROFILE_PICK_FIELDS, index) + [_words(t, labels)[1] for t in learned_likes]
    return Persona(
        text=text,
        query=_listing(list(dict.fromkeys(positive)), QUERY_LIMIT),
        hash=hashlib.sha256(f"{text}{PERSONA_VERSION}".encode("utf-8")).hexdigest(),
        likes=likes,
        passes=passes,
        crowd=crowd,
        stated=stated,
        personalized=state.personalized,
        activity=activity,
    )


def taste_profile(conn, user_id: int, now: datetime | None = None) -> dict:
    """GET /me/taste: the written profile and the numbers behind it (TasteProfile in
    contracts/openapi.yaml)."""
    now = now or datetime.now(timezone.utc)
    persona = describe(conn, user_id, now)
    return {
        "summary": persona.text,
        "personalized": persona.personalized,
        "likes": persona.likes,
        "passes": persona.passes,
        "crowd": persona.crowd,
        "stated": persona.stated,
        "activity": persona.activity,
        "as_of": now.isoformat(),
    }


# -- the numbers as TasteTerms ---------------------------------------------------------------

def _kind(tag: str, index: dict) -> str:
    """TasteTerm.kind: a source, a taxonomy category or subcategory, a general tag, or a keyword."""
    if tag.startswith(ranking.SOURCE_PREFIX):
        return "source"
    row = index.get(tag)
    if row is None:
        return "keyword"
    return row["kind"] if row["kind"] in ("category", "subcategory") else "tag"


def _words(tag: str, labels: dict) -> tuple[str, str]:
    """(kind, label) as ranking.attribute_labels names a tag; a keyword with no row
    reads as its slug's words."""
    return labels.get(tag) or ("keyword", tag.replace("-", " "))


def _strength(taste: float, biggest: float) -> int:
    share = abs(taste) / biggest if biggest > 0 else 0.0
    return next((dots for floor, dots in STRENGTH_STEPS if share >= floor), 1)


def _origin(state: ranking.TasteState, tag: str) -> str:
    """Where a taste mostly comes from, in its own direction: the profile's picks (the
    taste with them minus without), the user's own history (their part of the taste
    without the picks) or the crowd (the prior's part of the taste)."""
    taste = state.tastes(tag)
    _, confidence = state.tastes.evidence(tag)
    shares = {
        "stated": state.stated_share(tag),
        "revealed": state.revealed.own(tag),
        "crowd": (1.0 - confidence) * state.tastes.prior(tag),
    }
    sign = 1.0 if taste >= 0 else -1.0
    return max(shares, key=lambda origin: sign * shares[origin])


def _term(tag: str, taste: float, origin: str, biggest: float, index: dict, labels: dict,
          lists: _Lists) -> dict:
    return {"tag": tag, "kind": _kind(tag, index), "label": _words(tag, labels)[1],
            "taste": round(taste, 4), "strength": _strength(taste, biggest), "origin": origin}


# Two tags this alike on the events themselves (ranking.similarity, the co-occurrence
# table) are one interest in a list of them: the dev feed's film screenings carry the
# subcategory Film and the keywords "film" and "cinema" (0.85 alike), and a student who
# saved four of them read "leans toward: events about cinema, events about film, film
# events". A list names the strongest of such a group once.
SYNONYM = 0.6


@dataclass
class _Lists:
    """How the lists of a person's tastes are thinned, one tag per group of synonyms, and
    how they are ordered: by each tag's share in a score (its taste times its weight,
    ranking.modifier_weights, so "evening" sits below the topics it rode in on, as it
    does in the feed). GET /me/taste's TasteTerms carry that weighted taste too, since
    the profile page draws each bar from it (until 2026-11-18 they kept the plain taste,
    and a general tag's bar was twice what it counts for)."""
    weights: dict[str, float]
    similarity: dict
    labels: dict

    def size(self, tag: str, taste: float) -> float:
        return abs(self.weighted(tag, taste))

    def weighted(self, tag: str, taste: float) -> float:
        """The taste as a score counts it (ranking.Weighted)."""
        return taste * self.weights.get(tag, 1.0)

    def pick(self, ranked: list[str], limit: int) -> list[str]:
        """The first `limit` of `ranked` (strongest first) that are neither another one's
        synonym nor named the same way ("Film" and "film")."""
        out: list[str] = []
        names: set[str] = set()
        for tag in ranked:
            name = _words(tag, self.labels)[1].casefold()
            if name in names or any(pecking.similarity_of(self.similarity, tag, kept) >= SYNONYM for kept in out):
                continue
            out.append(tag)
            names.add(name)
            if len(out) == limit:
                break
        return out


def _taste_terms(state: ranking.TasteState, tastes: dict[str, float], index: dict,
                 labels: dict, lists: _Lists) -> tuple[list[dict], list[dict]]:
    """The user's strongest likes and passes, from the tastes the feed ranks by (picks
    included), each at the size a score counts it (_Lists.weighted): the tags with any
    evidence of the user's own, past the noise cut at that size, as a score cuts them."""
    tau = state.tastes.knobs.tau
    sized = {t: lists.weighted(t, a) for t, a in tastes.items()}
    likes = lists.pick(sorted((t for t, a in sized.items() if a >= tau), key=lambda t: (-sized[t], t)), TASTE_LIKES)
    passes = lists.pick(sorted((t for t, a in sized.items() if a <= -tau), key=lambda t: (sized[t], t)), TASTE_PASSES)
    biggest = max((abs(sized[t]) for t in likes + passes), default=0.0)
    return ([_term(t, sized[t], _origin(state, t), biggest, index, labels, lists) for t in likes],
            [_term(t, sized[t], _origin(state, t), biggest, index, labels, lists) for t in passes])


def _crowd_terms(pop: dict[str, float], index: dict, labels: dict, lists: _Lists) -> list[dict]:
    """What students here save most: the crowd's strongest positive tastes, at the size
    a score counts them."""
    sized = {t: lists.weighted(t, a) for t, a in pop.items()}
    best = lists.pick(sorted((t for t in sized if sized[t] > 0), key=lambda t: (-sized[t], t)), TASTE_CROWD)
    biggest = max((sized[t] for t in best), default=0.0)
    return [_term(t, sized[t], "crowd", biggest, index, labels, lists) for t in best]


def _learned(state: ranking.TasteState, learned: dict[str, float], lists: _Lists,
             did: ranking.Habits) -> tuple[list[str], list[str]]:
    """The tags the user's own history says they lean toward or usually pass on: their
    own part of the taste (no picks, no crowd prior), past the noise cut, resting on
    enough history for the feed to say the same in a reason: as much activity as "You've
    been looking at" for a lean, as many Not for me's and passes as "You often pass on"
    for a pass (cards merely seen are not passing on them)."""
    revealed, tau = state.revealed, state.revealed.knobs.tau
    own = {tag: revealed.own(tag) for tag in learned}
    likes = [t for t, a in own.items() if a >= tau and revealed.weight(t) >= ranking.SURE_LIKE]
    passes = [t for t, a in own.items() if a <= -tau and did.no.get(t, 0.0) >= ranking.SURE_OFTEN]
    likes.sort(key=lambda t: (-lists.size(t, own[t]), t))
    passes.sort(key=lambda t: (-lists.size(t, own[t]), t))
    return lists.pick(likes, LEARNED_LIKES), lists.pick(passes, LEARNED_PASSES)


# -- the text --------------------------------------------------------------------------------

def _label(index: dict, slug: str) -> str:
    """A taxonomy slug as users read it; one the taxonomy has since retired reads as its words."""
    row = index.get(slug)
    return row["label"] if row else slug.replace("-", " ")


def _picked_labels(stated: dict, names: tuple[str, ...], index: dict) -> list[str]:
    """The picks in these fields, in field order, as users read them: taxonomy labels,
    source labels. One mention each."""
    out: list[str] = []
    for name in names:
        for value in stated.get(name, ()):
            out.append(ranking.source_label(value) if name.endswith("sources") else _label(index, value))
    return list(dict.fromkeys(out))


def _interests(stated: dict, index: dict) -> list[str]:
    """The picked categories with their picked subcategories, "Arts & Culture, especially
    Film and Music", then the subcategories picked without their category, "Lecture
    (Academic)", each group in taxonomy order."""
    categories = list(dict.fromkeys(stated.get("categories", ())))
    subs: dict[str | None, list[str]] = {}
    for slug in dict.fromkeys(stated.get("subcategories", ())):
        subs.setdefault((index.get(slug) or {}).get("parent_slug"), []).append(slug)
    order = lambda slug: ((index.get(slug) or {}).get("sort_order") or 0, slug)  # noqa: E731
    out = []
    for cat in sorted(categories, key=order):
        named = [_label(index, s) for s in sorted(subs.get(cat, ()), key=order)]
        out.append(_label(index, cat) + (f", especially {_and(named)}" if named else ""))
    for cat in sorted((p for p in subs if p and p not in categories), key=order):
        out += [f"{_label(index, s)} ({_label(index, cat)})" for s in sorted(subs[cat], key=order)]
    out += [_label(index, s) for s in subs.get(None, ())]   # a subcategory the taxonomy no longer has
    return out


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _listing(labels: list[str], limit: int, sep: str = ", ") -> str:
    """As many labels as fit in `limit` characters, joined."""
    out = ""
    for label in labels:
        longer = f"{out}{sep}{label}" if out else label
        if len(longer) > limit:
            break
        out = longer
    return out


def _line(heading: str, items: list[str], limit: int, sep: str = ", ") -> str:
    """'Heading: a, b, c.' within `limit` characters, or "" when nothing fits."""
    listing = _listing(items, limit - len(heading) - len(": ."), sep)
    return f"{heading}: {listing}." if listing else ""


def _pick_words(index: dict, field: str, value: str) -> str:
    """A pick as the kind of event it names, in the reasons' words: "career fair events",
    "events that need registration", "online events", "Harvard Innovation Labs events";
    PREFERS_WORDS where those read badly as a preference."""
    if field.endswith("sources"):
        return ranking.attribute_words("source", ranking.source_label(value))
    if value in PREFERS_WORDS:
        return PREFERS_WORDS[value]
    return ranking.attribute_words("topic", _label(index, value), slug=value)


def _activity(activity: dict) -> str:
    """'Activity: hearted, saved or turned down 16 events in the last 6 weeks; 2 upcoming
    events saved.' (decisions are ranking.decisions_since: an RSVP, a heart or a Not for
    me, each event once); "" with nothing to count."""
    decisions, saved = activity["decisions"], activity["saved"]
    counts = []
    if decisions:
        counts.append(f"hearted, saved or turned down {decisions} {'event' if decisions == 1 else 'events'}"
                      " in the last 6 weeks")
    if saved:
        counts.append(f"{saved} upcoming {'event' if saved == 1 else 'events'} saved")
    return f"Activity: {'; '.join(counts)}." if counts else ""


def _text(stated: dict, index: dict, likes: list[str], passes: list[str], planning: int, activity: dict) -> str:
    """The labelled lines, in order, within TEXT_LIMIT: each line gets what is left."""
    general = list(dict.fromkeys(stated.get("tags", ())))
    who = [WHO_WORDS[t] for t in general if t in WHO_WORDS]
    prefers = [_pick_words(index, "tags", t) for t in general if t not in WHO_WORDS]
    less = list(dict.fromkeys(_pick_words(index, name, value)
                              for name in ranking.PROFILE_LESS_FIELDS for value in stated.get(name, ())))
    preference_lines = [
        ("Who", [_and(who)] if who else [], "; "),
        ("Interested in", _interests(stated, index), "; "),
        ("Prefers", prefers, ", "),
        ("Organizers they like", [ranking.source_label(s) for s in dict.fromkeys(stated.get("sources", ()))], ", "),
        ("Wants less of", less, ", "),
        ("From their activity, leans toward", likes, ", "),
        ("Usually passes on", passes, ", "),
    ]
    lines: list[str] = []
    budget = TEXT_LIMIT
    for heading, items, sep in preference_lines:
        line = _line(heading, items, budget, sep) if items else ""
        if line:
            lines.append(line)
            budget -= len(line) + 1
    if not lines:
        lines.append(NEW_USER_TEXT)
        budget -= len(NEW_USER_TEXT) + 1
    if planning:
        friends = f"Friends: {planning} {'friend has' if planning == 1 else 'friends have'} upcoming plans."
        if len(friends) <= budget:
            lines.append(friends)
            budget -= len(friends) + 1
    line = _activity(activity)
    if line and len(line) <= budget:
        lines.append(line)
    return "\n".join(lines)
