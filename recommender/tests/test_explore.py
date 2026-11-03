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
