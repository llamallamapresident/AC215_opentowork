"""The engagement model and its hooks into the totals.

What matters: implicit values order the way the evidence orders, a page left open
is not fascination, position never buys an event credit at serve time, the fit
keeps the priors until the data earns otherwise and recovers planted weights when
it does, and the implicit entries move the totals exactly as a rebuild says.
"""
import math
import random
from datetime import datetime, timedelta, timezone

from recommender import engagement, pecking

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)


def val(**agg):
    return engagement.implicit(agg)[0]


def test_values_order_with_the_evidence():
    passed = val(impressions=1, passes=1)
    seen_only = val(impressions=1)
    read = val(impressions=1, dwell_ms=20_000)
    opened = val(impressions=1, dwell_ms=20_000, details=1)
    linked = val(impressions=1, dwell_ms=20_000, details=1, links=1)
    assert passed < seen_only < read < opened < linked
    assert -1.0 <= passed and linked <= 1.0
    # An untouched impression is a quiet no, an engaged pair a real yes.
    assert seen_only < 0 < opened


def test_left_open_tab_is_not_fascination():
    two_minutes = val(impressions=1, dwell_ms=120_000)
    overnight = val(impressions=1, dwell_ms=8 * 3600 * 1000)
    assert overnight - two_minutes < 0.05  # saturation: barely more credit
    assert overnight < val(impressions=1, dwell_ms=20_000, links=1)  # never beats real action


def test_never_shown_says_nothing():
    value, confidence = engagement.implicit({})
    assert value == 0.0 and confidence == 0.0


def test_an_open_or_a_link_counts_without_an_impression():
    """The backend keeps no impression for a card seen on a list (its place there is not
    the user's choice), but opening the card or following its link still says something."""
    opened, confidence = engagement.implicit({"details": 1})
    assert confidence > 0 and opened > val(impressions=1)
    assert engagement.implicit({"links": 1})[0] > opened


def test_rank_never_buys_credit_at_serve_time():
    top = val(impressions=1, dwell_ms=10_000, rank=0)
    deep = val(impressions=1, dwell_ms=10_000, rank=25)
    assert top == deep


def test_repeated_impressions_without_action_sink():
    once = val(impressions=1)
    many = val(impressions=5)
    assert many < once


def test_fit_keeps_priors_on_thin_data():
    rows = [({"impressions": 1}, False)] * 50 + [({"impressions": 1, "links": 1}, True)] * 5
    weights, info = engagement.fit(rows)
    assert weights is None and info["kept_priors"]


TRUTH = {"bias": -1.0, "dwell": 2.0, "detail": 0.8, "link": 1.5, "pass_": -2.5,
         "seen_unmoved": -0.5, "rank": -0.6}


def planted_rows(n: int, seed: int = 7, truth: dict = TRUTH) -> list:
    """Pairs whose labels are drawn from a known logistic model."""
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        agg = {
            "impressions": rng.randint(1, 5),
            "dwell_ms": int(rng.expovariate(1 / 15) * 1000),
            "details": int(rng.random() < 0.25),
            "links": int(rng.random() < 0.1),
            "passes": int(rng.random() < 0.2),
            "rank": rng.randint(0, 30),
        }
        x = engagement.features(agg)
        z = truth["bias"] + sum(truth[k] * x[k] for k in engagement.FEATURES)
        rows.append((agg, rng.random() < 1 / (1 + math.exp(-z))))
    return rows


def test_fit_recovers_planted_weights():
    truth = TRUTH
    rows = planted_rows(4000)
    weights, info = engagement.fit(rows, shrink_pairs=40.0)
    # 0.70 is near this synthetic set's Bayes rate: the labels are noisy draws.
    assert weights is not None and info["auc"] > 0.70
    for k in engagement.FEATURES:  # signs recovered, including the position bias
        assert math.copysign(1, weights[k]) == math.copysign(1, truth[k]), k
    assert abs(weights["dwell"] - truth["dwell"]) < 0.8


# -- the retraining gate --------------------------------------------------------------------

def split(rows):
    """Train and holdout the way the nightly pass splits them, by a hash of each pair."""
    keyed = [(f"{i}:{i * 7}", row) for i, row in enumerate(rows)]
    train = [row for key, row in keyed if not engagement.is_holdout(key)]
    holdout = [row for key, row in keyed if engagement.is_holdout(key)]
    return train, holdout


def test_holdout_is_stable_and_about_a_fifth():
    keys = [f"{u}:{e}" for u in range(60) for e in range(50)]
    held = [k for k in keys if engagement.is_holdout(k)]
    assert 0.17 < len(held) / len(keys) < 0.23
    assert held == [k for k in keys if engagement.is_holdout(k)]  # the same pairs every night
    assert not engagement.is_holdout("1:2", share=0.0) and engagement.is_holdout("1:2", share=1.0)


def test_evaluate_measures_order_and_calibration():
    rows = planted_rows(3000, seed=3)
    truth = engagement.evaluate(TRUTH, rows)
    flipped = engagement.evaluate({k: -v for k, v in TRUTH.items()}, rows)
    overconfident = engagement.evaluate({k: 5 * v for k, v in TRUTH.items()}, rows)
    assert truth["n"] == 3000 and 0 < truth["positives"] < 3000
    assert truth["auc"] > 0.70 and flipped["auc"] < 0.30
    # Scaling every weight keeps the order (AUC) but ruins the probabilities (log loss).
    assert overconfident["auc"] == truth["auc"]
    assert overconfident["log_loss"] > truth["log_loss"] * 1.5
    assert engagement.evaluate(TRUTH, [])["auc"] is None


def test_the_gate_deploys_a_fit_that_beats_the_serving_weights():
    train, holdout = split(planted_rows(4000))
    weights, _ = engagement.fit(train, shrink_pairs=40.0)
    naive = {k: 0.0 for k in TRUTH} | {"bias": -1.0}  # serving weights that know nothing
    verdict = engagement.validate(weights, holdout, current=naive)
    assert verdict["accepted"] and verdict["reason"] == "passed", verdict
    assert all(check["passed"] for check in verdict["checks"])
    metrics = verdict["metrics"]
    assert metrics["candidate"]["auc"] > metrics["serving"]["auc"] == 0.5
    assert metrics["candidate"]["n"] == len(holdout)


def test_the_gate_keeps_the_serving_weights_when_the_fit_is_worse():
    _, holdout = split(planted_rows(4000))
    worse = {k: -v for k, v in TRUTH.items()}
    verdict = engagement.validate(worse, holdout, current=TRUTH)
    assert not verdict["accepted"] and verdict["reason"] == "auc_floor"
    # Above the floor but below what serves now: still rejected, by name.
    slightly = TRUTH | {"dwell": -1.0, "link": -1.0}
    verdict = engagement.validate(slightly, holdout, current=TRUTH)
    assert not verdict["accepted"] and verdict["reason"] in ("auc_vs_serving", "auc_floor")


def test_the_gate_rejects_an_overconfident_fit():
    _, holdout = split(planted_rows(4000))
    overconfident = {k: 4 * v for k, v in TRUTH.items()}
    verdict = engagement.validate(overconfident, holdout, current=TRUTH)
    assert not verdict["accepted"] and verdict["reason"] == "log_loss_vs_serving"


def test_the_gate_needs_enough_held_out_pairs_of_each_kind():
    _, holdout = split(planted_rows(200))
    verdict = engagement.validate(TRUTH, holdout, current=engagement.PRIORS)
    assert not verdict["accepted"] and verdict["reason"] == "enough_holdout"
    only_negatives = [({"impressions": 1}, False)] * 100
    verdict = engagement.validate(TRUTH, only_negatives, current=engagement.PRIORS)
    assert not verdict["accepted"] and verdict["reason"] == "enough_holdout"


def test_the_gate_rejects_diverged_weights():
    _, holdout = split(planted_rows(4000))
    verdict = engagement.validate(TRUTH | {"link": 40.0}, holdout, current=engagement.PRIORS)
    assert not verdict["accepted"] and verdict["reason"] == "weights_sane"
    verdict = engagement.validate(TRUTH | {"link": float("nan")}, holdout, current=engagement.PRIORS)
    assert not verdict["accepted"] and verdict["reason"] == "weights_sane"


def test_update_value_matches_rebuild_and_retracts_cleanly():
    tags = ["ai", "free-food"]
    t0, t1 = NOW - timedelta(days=10), NOW - timedelta(days=2)
    live = pecking.Totals()
    pecking.update(live, "going", t0, ["career"])
    pecking.update_value(live, -0.4, t1, tags, confidence=0.4)
    pecking.decay(live, NOW)
    rebuilt = pecking.rebuild_values(
        [(pecking.LADDER["going"], t0, 1.0, ["career"]), (-0.4, t1, 0.4, tags)], NOW)
    assert abs(live.W - rebuilt.W) < 1e-9 and abs(live.R - rebuilt.R) < 1e-9
    for slug in set(live.tags) | set(rebuilt.tags):
        assert abs(live.tags[slug].D - rebuilt.tags[slug].D) < 1e-9

    # Replacing the implicit with a newer estimate, then retracting it entirely,
    # leaves exactly the explicit outcome.
    pecking.update_value(live, 0.6, NOW, tags, confidence=0.4, previous=(-0.4, t1, 0.4))
    pecking.retract_value(live, (0.6, NOW, 0.4), NOW, tags)
    explicit_only = pecking.rebuild_values([(pecking.LADDER["going"], t0, 1.0, ["career"])], NOW)
    assert abs(live.W - explicit_only.W) < 1e-9 and abs(live.R - explicit_only.R) < 1e-9
    assert abs(live.tags["ai"].D) < 1e-9  # the implicit tags carry nothing


def test_population_prior_ranks_a_new_user_and_evidence_takes_over():
    population = {"ai": 0.5, "yoga": -0.3}
    newcomer = pecking.Tastes(pecking.Totals(), population=population)
    assert newcomer("ai") == 0.5 and newcomer("yoga") == -0.3 and newcomer("knitting") == 0.0

    # Three dislikes on ai events drag the taste below the population's +0.5.
    totals = pecking.Totals()
    for d in range(3):
        pecking.update(totals, "disliked", NOW - timedelta(days=d), ["ai"])
    sceptic = pecking.Tastes(totals, population=population)
    assert sceptic("ai") < 0.0  # own evidence beats the crowd
    assert sceptic("yoga") == -0.3  # untouched tags still inherit


def test_population_tastes_shrinks_the_lone_enthusiast():
    def tastes_with(n_likes):
        t = pecking.Totals()
        for d in range(n_likes):
            pecking.update(t, "going", NOW - timedelta(days=d), ["chess"])
        return pecking.Tastes(t)

    lone = pecking.population_tastes([tastes_with(1)])
    crowd = pecking.population_tastes([tastes_with(2) for _ in range(8)])
    assert 0 < lone["chess"] < crowd["chess"]
    assert crowd["chess"] <= 2.5  # bounded by the signal that went in


def test_an_enthusiasts_implicit_interest_reads_like_a_lurkers():
    """Each channel is centred on its own typical value. Ten goings on career push an
    enthusiast's explicit mean up; their engaged-but-unclicked wellness cards must
    still read as real interest, exactly as the same cards read for a lurker who
    never clicks anything. Before the two channels, the enthusiast's wellness taste
    was a quarter of the lurker's."""
    def engaged(totals):
        for i in range(4):
            pecking.update_value(totals, 0.7, NOW - timedelta(hours=i), ["wellness", "yoga"], confidence=0.4)
        for i in range(4):
            pecking.update_value(totals, -0.6, NOW - timedelta(hours=10 + i), ["arts"], confidence=0.4)

    enthusiast, lurker = pecking.Totals(), pecking.Totals()
    for d in range(10):
        pecking.update(enthusiast, "going", NOW - timedelta(days=d), ["career"])
    engaged(enthusiast)
    engaged(lurker)
    te, tl = pecking.Tastes(enthusiast), pecking.Tastes(lurker)
    assert te("wellness") > 0.3 and tl("wellness") > 0.3
    assert abs(te("wellness") - tl("wellness")) < 1e-9  # identical engagement, identical reading
    assert te("arts") < 0 and tl("arts") < 0            # the quiet no's still count against
    assert te("career") > te("wellness")                 # and the explicit channel still leads


def test_an_active_pass_counts_for_more_than_a_glance():
    """A swipe-away after a real look is nearly a decision; a card merely seen is not."""
    assert engagement.implicit({"impressions": 1})[1] == engagement.IMPLICIT_CONFIDENCE
    assert engagement.implicit({"impressions": 1, "passes": 1})[1] == engagement.IMPLICIT_CONFIDENCE_PASS
    assert engagement.IMPLICIT_CONFIDENCE_PASS > engagement.IMPLICIT_CONFIDENCE


def test_a_heart_stays_positive_for_a_must_go_user():
    """The explicit mean is taken over everything shown, with looked-at-and-left
    cards as the ladder's ignored rung. A user who presses Must go on thirty
    events and scrolls past a hundred more has a modest typical reaction, so a
    heart on something new reads as interest. Over actions alone their mean sat
    near +2 and the heart read as a dislike."""
    totals = pecking.Totals()
    for d in range(30):
        pecking.update(totals, "going", NOW - timedelta(hours=d), ["career"])
    for i in range(100):
        pecking.update_value(totals, -0.6, NOW - timedelta(minutes=i), [f"seen{i % 7}"], confidence=0.4)
    pecking.update(totals, "interested", NOW, ["wellness"])
    tastes = pecking.Tastes(totals)
    assert tastes.mu < 1.0                 # not the mean of the goings alone
    assert tastes("wellness") > 0.0        # the heart is interest
    assert tastes("career") > tastes("wellness")
