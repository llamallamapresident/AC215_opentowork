"""The exploration pass: variety at the top of a thin user's feed, fading with evidence."""
from datetime import datetime, timedelta, timezone

from recommender import pecking

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)


def ev(i, facet):
    return {"id": i, "facet": facet}


FACET = lambda e: e["facet"]  # noqa: E731


def test_diversify_spreads_categories_through_the_top():
    ranked = [ev(1, "arts"), ev(2, "arts"), ev(3, "arts"), ev(4, "academic"), ev(5, "career")]
    out = pecking.diversify(ranked, FACET, strength=1.0)
    assert [e["id"] for e in out] == [1, 4, 5, 2, 3]  # best of each facet first, nothing dropped
    assert {e["id"] for e in out} == {1, 2, 3, 4, 5}


def test_diversify_is_the_identity_at_zero_strength_and_without_facets():
    ranked = [ev(1, "arts"), ev(2, "arts"), ev(3, "academic")]
    assert pecking.diversify(ranked, FACET, strength=0.0) == ranked
    bare = [ev(1, None), ev(2, None), ev(3, None)]
    assert pecking.diversify(bare, FACET, strength=1.0) == bare


def test_diversify_gives_up_gracefully_when_everything_matches():
    ranked = [ev(i, "arts") for i in range(1, 6)]
    assert [e["id"] for e in pecking.diversify(ranked, FACET, strength=1.0)] == [1, 2, 3, 4, 5]


def test_explore_strength_fades_with_evidence():
    totals = pecking.Totals()
    assert pecking.explore_strength(totals) == 1.0
    for d in range(5):
        pecking.update(totals, "interested", NOW - timedelta(days=d), ["t"])
    assert 0.4 < pecking.explore_strength(totals) < 0.6
    for d in range(10):
        pecking.update(totals, "interested", NOW - timedelta(days=d), [f"t{d}"])
    assert pecking.explore_strength(totals) == 0.2  # the floor: a trickle of variety stays on
    assert pecking.explore_strength(totals, floor=0.0) == 0.0


def test_explore_slots_reserve_every_fifth_card_for_something_new():
    ranked = [ev(i, "arts") for i in range(1, 9)] + [ev(9, "wellness"), ev(10, "career")]
    out = [e["id"] for e in pecking.explore_slots(ranked, FACET, every=5)]
    # Slot 5 goes to the best unseen facet (wellness, ranked 9th); slot 10 to career.
    assert out[4] == 9 and out[9] == 10
    assert sorted(out) == list(range(1, 11))  # nothing dropped


def test_explore_slots_do_nothing_when_every_facet_is_already_up_top():
    ranked = [ev(1, "arts"), ev(2, "career"), ev(3, "wellness"), ev(4, "arts"), ev(5, "arts"), ev(6, "career")]
    assert pecking.explore_slots(ranked, FACET, every=5) == ranked
    bare = [ev(i, None) for i in range(1, 12)]
    assert pecking.explore_slots(bare, FACET) == bare


def test_explore_slots_alternate_something_new_with_the_crowds_pick():
    ranked = [ev(i, "arts") for i in range(1, 9)] + [ev(9, "wellness"), ev(10, "career"),
                                                      ev(11, "social"), ev(12, "tech")]
    crowd = lambda e: 1.0 if e["id"] == 12 else 0.0  # noqa: E731  the campus loves the last-ranked event
    out = [e["id"] for e in pecking.explore_slots(ranked, FACET, every=5, crowd=crowd)]
    assert out[4] == 9     # slot 5: something new (the best unseen facet)
    assert out[9] == 12    # slot 10: what the campus likes, from the bottom of the list
    assert sorted(out) == list(range(1, 13))


def test_explore_slots_go_to_the_least_known_category():
    ranked = [ev(i, "arts") for i in range(1, 9)] + [ev(9, "wellness"), ev(10, "career")]
    confidence = {"arts": 0.9, "wellness": 0.25, "career": 0.05}  # career is the least known
    out = [e["id"] for e in pecking.explore_slots(ranked, FACET, every=5, known=confidence.get)]
    assert out[4] == 10   # not the better-ranked wellness: the one the ranker knows least about
    everything_known = lambda f: 1.0  # noqa: E731
    assert pecking.explore_slots(ranked, FACET, every=5, known=everything_known) == ranked


def test_familiarity_fades_so_a_judged_category_gets_a_second_look():
    totals = pecking.Totals()
    pecking.update(totals, "interested", NOW - timedelta(days=1), ["wellness"])
    pecking.update(totals, "interested", NOW - timedelta(days=1), ["wellness"])
    fresh = pecking.Tastes(totals)
    assert fresh.familiarity("wellness", NOW) > 0.3          # just judged: known
    assert fresh.familiarity("wellness", NOW + timedelta(days=14)) < 0.15  # a fortnight on: worth another look
    assert fresh.familiarity("career", NOW) == 0.0           # never met
    assert fresh.evidence("wellness")[1] > 0.3               # the taste itself still remembers


def test_spread_allocates_slots_in_proportion_to_the_crowds_taste():
    """A topic that owns the top twenty on its own must not own the feed for a
    user with no history. With equal crowd weights the categories alternate. The
    weights are crowd scores on the ladder scale and shares follow the Boltzmann
    rule at half a ladder step: a half-step lead is e times the share, so a topic
    the crowd leans to (+0.5) against two it ignores (0) takes about half the
    slots, and a topic the crowd dislikes (-2) sits at the floor share but is
    still in the first thirty."""
    others = [ev(20 + i, f) for i, f in enumerate(["social", "arts", "career"] * 6, start=1)]
    ranked = [ev(i, "wellness") for i in range(1, 21)] + others
    even = [FACET(e) for e in pecking.spread(ranked, FACET)]
    assert sorted(even[:4]) == ["arts", "career", "social", "wellness"]
    keen = {"wellness": 0.5, "social": 0.0, "arts": 0.0, "career": -2.0}
    out = [FACET(e) for e in pecking.spread(ranked, FACET, weight=keen.get)]
    top12 = out[:12]
    assert top12.count("wellness") >= 5 and top12.count("wellness") <= 8   # about half
    assert "career" in out[:30]                                            # the floor keeps it in
    # Shares are continuous and absolute, so a disliked topic that becomes less
    # disliked gains share before the crowd likes it at all.
    warming = dict(keen, career=-0.5)
    assert [FACET(e) for e in pecking.spread(ranked, FACET, weight=warming.get)][:30].count("career")         > out[:30].count("career")
    assert out.index("wellness") == 0                                      # rank order within a category
    assert sorted(e["id"] for e in pecking.spread(ranked, FACET)) == sorted(e["id"] for e in ranked)
    light = [FACET(e) for e in pecking.diversify(ranked, FACET, strength=0.2)]
    assert light[:8].count("wellness") == 8     # an established user keeps the light touch


def _ev(i, score=1.0, **drivers):
    return {"id": i, "score": score, "drivers": drivers}


def _vary(events, **kw):
    return pecking.vary(events, lambda e: e["score"], lambda e: e["drivers"], **kw)


def test_vary_lets_something_else_in_once_a_run_goes_on():
    """Eight cards resting on one school's taste, well ahead of three resting on other
    things: the favourite leads for a few cards, then the penalty for sameness has grown
    enough to let another kind in, and the favourite comes back after it."""
    loved = [_ev(i, 1.0 - i * 0.01, school=0.6, policy=0.3) for i in range(8)]
    others = [_ev(10 + i, 0.5, **{f"topic{i}": 0.5}) for i in range(3)]
    out = [e["id"] for e in _vary(loved + others)]
    assert out[:2] == [0, 1]                         # the favourite leads
    assert any(i >= 10 for i in out[2:5])           # then something else, after a while
    assert out.index(2) < out.index(12)             # and the favourite comes back
    assert sorted(out) == sorted(e["id"] for e in loved + others)   # nothing dropped


def test_vary_waits_longer_when_the_favourite_is_far_ahead():
    loved = [_ev(i, 1.0, school=0.8) for i in range(8)]
    near = [_ev(20, 0.7, other=0.7)]
    far = [_ev(20, 0.2, other=0.2)]
    first_near = [e["id"] for e in _vary(loved + near)].index(20)
    first_far = [e["id"] for e in _vary(loved + far)].index(20)
    assert first_near < first_far


def test_vary_never_pulls_in_what_the_user_scored_down():
    loved = [_ev(i, 1.0, school=0.8) for i in range(6)]
    rejected = [_ev(9, -0.4, other_school=0.4)]
    assert [e["id"] for e in _vary(loved + rejected)][-1] == 9


def test_vary_sees_any_tag_the_score_rests_on_not_one_facet():
    """Cards from six different sources, all resting on one keyword, are a run too."""
    same_topic = [_ev(i, 1.0 - i * 0.01, **{"machine-learning": 0.7, f"source{i}": 0.1}) for i in range(6)]
    other = [_ev(20, 0.75, jazz=0.75)]
    assert 20 in [e["id"] for e in _vary(same_topic + other)][:5]


def test_vary_is_the_identity_without_weight_and_when_cards_already_differ():
    mixed = [_ev(i, 1.0 - i * 0.01, **{f"t{i}": 0.5}) for i in range(8)]
    assert _vary(mixed) == mixed
    alike = [_ev(i, 1.0 - i * 0.01, a=0.5) for i in range(5)] + [_ev(9, 0.9, b=0.5)]
    assert _vary(alike, weight=0) == alike


def test_drivers_are_the_taste_terms_of_the_attribution():
    terms = [{"part": "taste", "tag": "jazz", "value": 0.4}, {"part": "taste", "tag": "evening", "value": -0.2},
             {"part": "time", "value": 0.1}]
    assert pecking.drivers(terms) == {"jazz": 0.4, "evening": 0.2}
