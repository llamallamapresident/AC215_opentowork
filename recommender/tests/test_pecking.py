"""Pecking Order on synthetic users: the cases from DESIGN.md 2.10 and PLAN.md.

Plain asserts only, so the file runs under pytest and under a bare interpreter.
"""
import math
import random
from datetime import datetime, timedelta, timezone

from recommender import pecking as po

NOW = datetime(2026, 10, 29, 12, tzinfo=timezone.utc)


def days_ago(n: float) -> datetime:
    return NOW - timedelta(days=n)


def build(outcomes) -> po.Totals:
    """[(outcome, days_ago, tags), ...] -> totals at NOW."""
    return po.rebuild([(o, days_ago(d), tags) for o, d, tags in outcomes], NOW)


class Fixed:
    """Tastes given directly, for the scoring tests."""
    def __init__(self, values):
        self.values = values

    def __call__(self, tag):
        return self.values.get(tag, 0.0)


def close_totals(a: po.Totals, b: po.Totals) -> bool:
    if set(a.tags) != set(b.tags):
        return False
    ok = all(math.isclose(x, y, abs_tol=1e-9) for x, y in [(a.W, b.W), (a.R, b.R), (a.Q, b.Q)])
    return ok and all(math.isclose(a.tags[t].D, b.tags[t].D, abs_tol=1e-9)
                      and math.isclose(a.tags[t].R, b.tags[t].R, abs_tol=1e-9) for t in a.tags)


# -- outcomes -------------------------------------------------------------------------

def test_resolve_latest_action_wins():
    t1, t2 = days_ago(5), days_ago(1)
    assert po.resolve("going", t1, "dislike", t2) == ("going", t1)        # the RSVP wins
    assert po.resolve("interested", t1, None, None) == ("interested", t1)
    assert po.resolve(None, None, "like", t2) == ("interested", t2)       # the heart is interested
    assert po.resolve(None, None, "dislike", t2) == ("disliked", t2)
    assert po.resolve(None, None, "skip", t2) is None                     # the heart taken back
    assert po.resolve(None, None, None, None) is None


def test_unknown_outcome_is_an_error():
    try:
        po.update(po.Totals(), "loved", NOW, ["a"])
    except ValueError as exc:
        assert "loved" in str(exc)
    else:
        raise AssertionError("expected ValueError")


# -- decay ----------------------------------------------------------------------------

def test_an_outcome_halves_every_three_weeks():
    # The half-life is 21 days (semester scale; DESIGN.md's 90 was amended on
    # 2026-11-03, see decision 0006): a month-old enthusiasm must be outweighable
    # by a week of walking past.
    H = po.DEFAULT.half_life_days
    assert H == 21.0
    totals = build([("going", H, ["a"])])
    assert math.isclose(totals.W, 0.5) and math.isclose(totals.tags["a"].D, 0.5)
    assert math.isclose(totals.R, 1.0)                   # weight halves, the value does not
    assert math.isclose(build([("going", 2 * H, ["a"])]).W, 0.25)


def test_lazy_decay_equals_decaying_every_night():
    nightly = build([("going", 30, ["a"]), ("disliked", 10, ["b"])])
    lazy = build([("going", 30, ["a"]), ("disliked", 10, ["b"])])
    for night in range(1, 31):
        po.decay(nightly, NOW + timedelta(days=night))
    po.decay(lazy, NOW + timedelta(days=30))
    assert close_totals(nightly, lazy)


# -- totals: incremental equals rebuilt --------------------------------------------------

def test_rebuild_matches_incremental_updates_with_changed_minds():
    rng = random.Random(7)
    pool = ["a", "b", "c", "d", "e"]
    tags_of = {i: rng.sample(pool, k=rng.randint(1, 3)) for i in range(30)}
    actions = sorted((rng.uniform(0, 120), rng.randrange(30), rng.choice(["going", "interested", "disliked"]))
                     for _ in range(80))
    live, latest = po.Totals(), {}
    for day, ev, outcome in actions:
        at = NOW - timedelta(days=120 - day)
        po.update(live, outcome, at, tags_of[ev], previous=latest.get(ev))
        latest[ev] = (outcome, at)
    assert len(actions) > len(latest)                   # some events were acted on more than once
    po.decay(live, NOW)
    rebuilt = po.rebuild([(o, at, tags_of[ev]) for ev, (o, at) in latest.items()], NOW)
    assert close_totals(live, rebuilt)


def test_updates_out_of_time_order_still_agree_with_rebuild():
    outcomes = [("going", days_ago(1), ["a", "b"]), ("disliked", days_ago(40), ["b"]), ("interested", days_ago(20), ["c"])]
    live = po.Totals()
    for o, at, tags in outcomes:          # newest first, then older ones
        po.update(live, o, at, tags)
    assert close_totals(po.decay(live, NOW), po.rebuild(outcomes, NOW))


def test_changing_your_mind_leaves_no_trace_of_the_old_answer():
    live = po.Totals()
    po.update(live, "going", days_ago(2), ["a"])
    po.update(live, "disliked", days_ago(1), ["a"], previous=("going", days_ago(2)))
    po.decay(live, NOW)
    assert close_totals(live, build([("disliked", 1, ["a"])]))


def test_retracting_an_outcome_leaves_nothing_behind():
    live = po.Totals()
    po.update(live, "going", days_ago(3), ["a", "b"])
    po.retract(live, ("going", days_ago(3)), days_ago(1), ["a", "b"])
    po.decay(live, NOW)
    for value in (live.W, live.R, live.Q, live.tags["a"].D, live.tags["a"].R, live.tags["b"].D):
        assert math.isclose(value, 0.0, abs_tol=1e-12)
    assert po.Tastes(live)("a") == 0.0                    # a tag with no weight left has no taste


def test_retract_agrees_with_a_rebuild_of_what_remains():
    kept = [("going", days_ago(10), ["a"]), ("disliked", days_ago(5), ["b", "c"])]
    gone = ("interested", days_ago(7), ["a", "c"])
    live = po.Totals()
    for o, at, tags in kept + [gone]:
        po.update(live, o, at, tags)
    po.retract(live, (gone[0], gone[1]), days_ago(2), gone[2])
    assert close_totals(po.decay(live, NOW), po.rebuild(kept, NOW))


# -- centring and tastes ------------------------------------------------------------------

def test_habitual_disliker_reads_milder():
    disliker = po.Tastes(build([("disliked", 1, ["x"])] * 20 + [("going", 1, ["y"])] * 2))
    enthusiast = po.Tastes(build([("disliked", 1, ["x"])] * 2 + [("going", 1, ["y"])] * 18))
    assert disliker("x") < 0 and enthusiast("x") < 0
    assert disliker("x") > enthusiast("x")                 # the same dislike means less from a habitual disliker
    assert disliker("y") > 0 and disliker("y") > abs(disliker("x"))   # and their rare "going" stands out


def test_taste_grows_on_the_cautious_curve():
    k = po.DEFAULT.k
    for n in (1, 3, 9):
        tastes = po.Tastes(build([("going", 0, ["jazz"])] * n))     # today, so every weight is exactly 1
        bar, c = tastes.evidence("jazz")
        assert math.isclose(c, n / (n + k))                 # 1/4, 1/2, 3/4 of the way at k = 3
        assert math.isclose(tastes("jazz"), c * bar)        # zero prior: taste is confidence times the data
        assert 0 < tastes("jazz") < bar                     # bounded by prior and data mean


def test_new_user_has_no_tastes():
    tastes = po.Tastes(po.Totals())
    assert tastes("anything") == 0.0 and tastes.known() == {}
    assert (tastes.mu, tastes.sigma) == (0.0, 1.0)


def test_new_tag_inherits_from_its_neighbours():
    totals = build([("going", 1, ["ai"])] * 5 + [("disliked", 1, ["crafts"])] * 5)
    alone = po.Tastes(totals)
    assert alone("llm-agents") == 0.0                      # identity similarity: nothing to inherit
    sim = {"llm-agents": {"ai": 0.8}}
    with_neighbours = po.Tastes(totals, similarity=sim)
    assert math.isclose(with_neighbours("llm-agents"), with_neighbours("ai"))   # one neighbour: its zero-prior taste
    assert with_neighbours("llm-agents") > 0
    assert with_neighbours("ai") == alone("ai")           # a tag with evidence and no neighbours is unchanged


# -- scoring ----------------------------------------------------------------------------

def test_one_strong_tag_beats_many_lukewarm_ones():
    tastes = Fixed({"strong": 1.0, "l1": 0.4, "l2": 0.4, "l3": 0.4, "l4": 0.4})
    lukewarm = ["l1", "l2", "l3", "l4"]
    assert po.score(["strong"], tastes) > po.score(lukewarm, tastes)                    # p = 2
    plain_sum = po.Knobs(p=1.0)
    assert po.score(["strong"], tastes, knobs=plain_sum) < po.score(lukewarm, tastes, knobs=plain_sum)
    assert math.isclose(po.score(lukewarm, tastes, knobs=plain_sum), 1.6)
    nearly_max = po.Knobs(p=60.0)
    assert math.isclose(po.score(lukewarm, tastes, knobs=nearly_max), 0.4, rel_tol=0.03)


def test_similar_tags_are_not_counted_twice():
    tastes = Fixed({"ai": 0.7, "machine-learning": 0.7})
    both = ["ai", "machine-learning"]
    assert math.isclose(po.score(both, tastes), math.sqrt(2 * 0.49))
    sim = {"ai": {"machine-learning": 0.9}}
    assert math.isclose(po.score(both, tastes, similarity=sim), math.sqrt(0.49 + (0.1 * 0.7) ** 2))
    assert math.isclose(po.score(list(reversed(both)), tastes, similarity=sim),
                        po.score(both, tastes, similarity=sim))          # order of the tags does not matter


def test_negatives_are_kept_apart_from_positives():
    assert math.isclose(po.score(["bad"], Fixed({"bad": -1.0})), -1.0)   # an even power must not flip a dislike
    mixed = Fixed({"good": 1.0, "bad": -1.0})
    assert math.isclose(po.score(["good", "bad"], mixed), 0.0)
    assert math.isclose(po.score(["good", "bad"], mixed, knobs=po.Knobs(lam=2.0)), -1.0)


def test_tiny_tastes_are_noise():
    assert po.score(["meh"], Fixed({"meh": 0.05})) == 0.0
    assert po.score(["meh"], Fixed({"meh": 0.05}), knobs=po.Knobs(tau=0.0)) > 0.0


# -- ranking ------------------------------------------------------------------------------

def test_new_user_sees_soonest_first():
    events = [{"id": 3, "start_time": days_ago(-3), "tags": ["a"]},
              {"id": 1, "start_time": days_ago(-1), "tags": ["b"]},
              {"id": 2, "start_time": days_ago(-2), "tags": ["c"]},
              {"id": 0, "start_time": days_ago(-1), "tags": ["d"]}]
    assert [e["id"] for e in po.rank(events, po.Tastes(po.Totals()))] == [0, 1, 2, 3]


def test_history_reorders_the_feed():
    tastes = po.Tastes(build([("going", 3, ["jazz", "evening"])] * 3 + [("disliked", 3, ["career-fair"])] * 3))
    events = [{"id": 1, "start_time": days_ago(-1), "tags": ["career-fair", "free"]},
              {"id": 2, "start_time": days_ago(-2), "tags": ["lecture"]},
              {"id": 3, "start_time": days_ago(-3), "tags": ["jazz"]}]
    assert [e["id"] for e in po.rank(events, tastes)] == [3, 2, 1]
