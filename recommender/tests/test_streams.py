"""The parts of a score beyond the tags (the clock, the neighbours), the similarity
learned from co-occurrence, and two fixes from the 2026-11-05 review: the explicit
spread's floor and exploration that counts implicit evidence."""
import math
from datetime import datetime, timedelta, timezone

from recommender import pecking as po

NOW = datetime(2026, 11, 5, 12, tzinfo=timezone.utc)


class Fixed:
    def __init__(self, values):
        self.values = values

    def __call__(self, tag):
        return self.values.get(tag, 0.0)


def seen(totals, n, tags=("t",), value=-0.6):
    """n merely-seen cards, the way the implicit channel records them."""
    for i in range(n):
        po.update_value(totals, value, NOW - timedelta(hours=i), tags, confidence=0.4)


# -- the review's fixes --------------------------------------------------------------

def test_a_heavy_browsers_heart_is_not_six_spreads():
    light, heavy = po.Totals(), po.Totals()
    seen(heavy, 1000)
    for totals in (light, heavy):
        po.update(totals, "interested", NOW, ["jazz"])
    (mu_l, s_l), (mu_h, s_h) = po.centre(light), po.centre(heavy)
    assert (1 - mu_l) / s_l < 1.2                  # a light user's heart: about one spread
    assert (1 - mu_h) / s_h <= 2.0 + 1e-9          # a heavy browser's: at most two, the floor
    assert s_h == po.DEFAULT.sigma_floor


def test_a_lurker_earns_a_personal_feed_from_looks_alone():
    totals = po.Totals()
    assert po.explore_strength(totals) == 1.0       # nothing known: the crowd's shares
    seen(totals, 5)
    assert po.explore_strength(totals) < 1.0        # any evidence: the personal path
    seen(totals, 30)
    assert po.explore_strength(totals) == 0.2       # a few dozen looks: down to the floor


# -- the clock -----------------------------------------------------------------------

def test_the_clock_orders_a_new_users_feed_and_decides_among_near_equals():
    events = [{"id": i, "start_time": NOW + timedelta(days=d), "tags": ["x"]} for i, d in enumerate((9, 1, 30))]
    assert [e["id"] for e in po.rank(events, Fixed({}), now=NOW)] == [1, 0, 2]
    # Two events the user likes the same: the sooner one first.
    jazz = [{"id": 1, "start_time": NOW + timedelta(days=20), "tags": ["jazz"]},
            {"id": 2, "start_time": NOW + timedelta(days=2), "tags": ["jazz"]}]
    assert [e["id"] for e in po.rank(jazz, Fixed({"jazz": 1.0}), now=NOW)] == [2, 1]


def test_a_real_taste_still_beats_the_clock():
    events = [{"id": 1, "start_time": NOW + timedelta(days=40), "tags": ["jazz"]},
              {"id": 2, "start_time": NOW, "tags": ["yoga"]}]
    assert [e["id"] for e in po.rank(events, Fixed({"jazz": 0.8}), now=NOW)] == [1, 2]
    assert po.time_bonus(NOW, NOW) == po.DEFAULT.time_weight
    assert po.time_bonus(NOW - timedelta(days=3), NOW) == po.DEFAULT.time_weight  # under way: now
    assert po.time_bonus(NOW + timedelta(days=7), NOW) == po.DEFAULT.time_weight / math.e
    assert po.time_bonus(None, NOW) == 0.0 and po.time_bonus(NOW, None) == 0.0


# -- the neighbours ------------------------------------------------------------------

def test_neighbour_support_adds_and_saturates():
    assert po.neighbour_bonus(0.0) == 0.0
    one, three, thirty = po.neighbour_bonus(0.5), po.neighbour_bonus(1.5), po.neighbour_bonus(15.0)
    assert 0 < one < three < thirty <= po.DEFAULT.neighbour_weight
    assert thirty > 0.99 * po.DEFAULT.neighbour_weight


def test_components_add_up_and_name_their_parts():
    parts = po.components(["jazz"], Fixed({"jazz": 1.0}), start_time=NOW, now=NOW, support=1.0)
    assert set(parts) == {"taste", "time", "neighbours"}
    assert parts["taste"] == 1.0 and parts["time"] == po.DEFAULT.time_weight
    assert math.isclose(po.total(parts), 1.0 + po.DEFAULT.time_weight + po.neighbour_bonus(1.0))
    events = [{"id": 1, "start_time": NOW, "tags": ["x"]}, {"id": 2, "start_time": NOW, "tags": ["x"]}]
    assert [e["id"] for e in po.rank(events, Fixed({}), now=NOW, support={2: 2.0})] == [2, 1]


def test_neighbours_are_the_users_with_the_same_tastes():
    def user(likes, dislikes=()):
        t = po.Totals()
        for i, tag in enumerate(likes):
            po.update(t, "going", NOW - timedelta(hours=i), [tag])
        for i, tag in enumerate(dislikes):
            po.update(t, "disliked", NOW - timedelta(hours=i), [tag])
        return po.Tastes(t)
    users = {1: user(["jazz", "concert"], ["career"]), 2: user(["jazz", "theater"], ["career"]),
             3: user(["career", "consulting"], ["jazz"]), 4: po.Tastes(po.Totals())}
    nb = po.neighbours(users)
    assert nb[1][0][0] == 2 and nb[2][0][0] == 1          # the two jazz lovers find each other
    assert all(other != 3 for other, _ in nb[1])          # the career fan is nobody's neighbour here
    assert 4 not in nb                                    # no evidence, no neighbours
    assert all(0.1 <= s <= 1.0 + 1e-9 for pairs in nb.values() for _, s in pairs)


# -- similarity from use -------------------------------------------------------------

def test_cooccurrence_finds_the_tags_that_ride_together():
    bags = [["tech", "ai", "machine-learning", "free-food"]] * 10 + [["tech", "ai"]] * 5 \
        + [["arts", "jazz", "free-food"]] * 10 + [["arts", "jazz"]] * 5 + [["rare", "ai"]]
    sim = po.cooccurrence(bags)
    assert sim["ai"]["machine-learning"] > 0.6                  # synonyms on the same events (10 of ai's 16, all of ml's 10)
    assert sim["tech"]["ai"] > sim["tech"].get("free-food", 0)   # a category and its own keyword
    assert "jazz" not in sim["ai"]                               # never together: nothing
    assert "rare" not in sim and "rare" not in sim.get("ai", {})  # under min_count
    assert sim["ai"]["machine-learning"] == sim["machine-learning"]["ai"]


def test_the_discount_counts_synonyms_once():
    sim = {"ai": {"machine-learning": 0.9}}
    tastes = Fixed({"ai": 1.0, "machine-learning": 1.0})
    assert math.isclose(po.score(["ai", "machine-learning"], tastes), math.sqrt(2))
    assert math.isclose(po.score(["ai", "machine-learning"], tastes, similarity=sim), math.sqrt(1 + 0.01))


# -- the score, term by term ---------------------------------------------------------

def test_attribution_sums_to_the_score_the_feed_sorts_by():
    """Every reason the feed shows is one of these terms, so they must add up to the
    total exactly, whatever mix of likes, dislikes, synonyms, clock and neighbours."""
    import random

    rng = random.Random(11)
    sim = {"ai": {"machine-learning": 0.8}, "jazz": {"concert": 0.3}}
    for _ in range(200):
        tastes = Fixed({t: rng.uniform(-1.5, 1.5) for t in ("ai", "machine-learning", "jazz", "concert", "free", "x")})
        tags = rng.sample(sorted(tastes.values), rng.randint(0, 6))
        start = NOW + timedelta(days=rng.uniform(-1, 30))
        support = rng.choice([0.0, 0.4, 2.0])
        terms = po.attribution(tags, tastes, start_time=start, now=NOW, support=support, similarity=sim)
        parts = po.components(tags, tastes, start_time=start, now=NOW, support=support, similarity=sim)
        assert math.isclose(sum(t["value"] for t in terms), po.total(parts), abs_tol=1e-9)
        assert all(t["value"] != 0 for t in terms)


def test_a_tags_part_splits_into_the_users_own_evidence_and_the_crowds():
    totals = po.Totals()
    for i in range(3):
        po.update(totals, "going", NOW - timedelta(hours=i), ["jazz"])
    tastes = po.Tastes(totals, population={"jazz": 0.5, "poetry": 0.4})
    terms = {t["tag"]: t for t in po.attribution(["jazz", "poetry"], tastes) if t["part"] == "taste"}
    jazz, poetry = terms["jazz"], terms["poetry"]
    assert jazz["own"] > jazz["crowd"] > 0                   # mostly the user's own goings
    assert poetry["own"] == 0 and poetry["crowd"] == poetry["value"] > 0   # the crowd alone
    assert math.isclose(jazz["own"] + jazz["crowd"], jazz["value"])
    # And how much history each rests on, so the words can be as sure as the evidence.
    assert 2.9 < jazz["evidence"] <= 3.0 and poetry["evidence"] == 0.0


def test_dislikes_are_negative_terms_and_far_events_have_no_clock_term():
    tastes = Fixed({"jazz": 1.0, "recruiting": -0.8})
    terms = po.attribution(["jazz", "recruiting"], tastes, start_time=NOW + timedelta(days=60), now=NOW)
    by_tag = {t.get("tag", t["part"]): t["value"] for t in terms}
    assert by_tag["jazz"] > 0 > by_tag["recruiting"]
    assert "time" not in by_tag or by_tag["time"] < 0.001


def test_a_new_users_first_minute_does_not_turn_a_common_tag_against_them():
    """The fresh account of 2026-11-05: read two cards, glanced at two and moved on,
    hearted one, every one of them in person. Its first feed said "You often pass on
    in person events". Against a typical look that starts at the look that says
    nothing, a glance is a mild no for what is particular to its card, and the tag
    on every card is not held against the user."""
    from recommender import engagement

    totals = po.Totals()
    read = engagement.implicit({"impressions": 1, "dwell_ms": 17_000})
    glance = engagement.implicit({"impressions": 1, "dwell_ms": 2_500, "passes": 1})
    for i, tags in enumerate((["in-person", "policy"], ["in-person", "food"])):
        po.update_value(totals, read[0], NOW - timedelta(minutes=5 - i), tags, confidence=read[1])
    for i, tags in enumerate((["in-person", "library"], ["in-person", "library", "tours"])):
        po.update_value(totals, glance[0], NOW - timedelta(minutes=3 - i), tags, confidence=glance[1])
    po.update(totals, "interested", NOW, ["in-person", "policy"])
    tastes = po.Tastes(totals)
    assert tastes("in-person") >= 0.0
    assert tastes("library") < 0.0 < tastes("policy")


def test_a_card_seen_and_left_alone_says_nothing_to_a_new_user():
    totals = po.Totals()
    po.update_value(totals, po.IMPLICIT_NEUTRAL, NOW, ["walked-past"], confidence=0.4)
    bar, _ = po.Tastes(totals).evidence("walked-past")
    assert abs(bar) < 1e-9
