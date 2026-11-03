"""Seeded regression tests on the simulation: these assert the STORY (ordering,
adaptation, invariants) on fixed seeds, not universal truths. If a deliberate
model change moves a number past a bound, re-run, read the new report, and move
the bound knowingly.
"""
from datetime import datetime, timedelta, timezone

from recommender import pecking

from synth import behave, simulate
from synth.metrics import final_third_mean


def test_deterministic_by_seed():
    a = simulate.run(users_n=10, events_n=80, days=4, seed=3)
    b = simulate.run(users_n=10, events_n=80, days=4, seed=3)
    assert a == b
    c = simulate.run(users_n=10, events_n=80, days=4, seed=4)
    assert a["policies"]["personalized"]["cum_positives"] != c["policies"]["personalized"]["cum_positives"]


def test_scenarios_have_their_shapes(sim, shift_sim, rescue_sim):
    # learning: same population, nobody shifts; shift: the same seed does shift;
    # rescue: personalized only, started from the naive priors.
    assert sim["adaptation"]["shift_day"] is None and sim["config"]["shift"] is False
    assert shift_sim["adaptation"]["shift_day"] is not None
    assert set(shift_sim["adaptation"]["exposure"]) == {"personalized", "population", "oracle"}
    assert list(rescue_sim["policies"]) == ["personalized"]
    assert rescue_sim["config"]["priors"] == "naive"


def test_refit_is_neutral_with_shipped_priors():
    """The learning chart shows no step at the refit markers, and should not:
    the shipped priors are near-optimal here, so a paired same-seed run that
    never refits lands within noise of one that does."""
    size = dict(users_n=16, events_n=120, days=9, seed=5, shift=False)
    with_refit = simulate.run(refit=True, **size)
    without = simulate.run(refit=False, **size)
    assert with_refit["fit"], "the refit never ran, so this compares nothing"
    a = final_third_mean(with_refit["policies"]["personalized"]["hit10"])
    b = final_third_mean(without["policies"]["personalized"]["hit10"])
    assert abs(a - b) < 0.05


def test_wrong_priors_hurt_early_and_the_system_heals(sim, rescue_sim, rescue_norefit_sim):
    """Started from the 'all engagement is interest' ladder, the personalized run
    is visibly hurt before the first refit, then settles near the shipped run.
    The honest part (measured, not assumed): the healer is the architecture more
    than the refit — explicit outcomes enter at confidence 1.0 and replace the
    pair's implicit entry, so the never-refit twin heals too. The fit still
    learns the right DIRECTIONS from the data, even where the effect on
    hit-rate is within noise."""
    first = min(r["day"] for r in rescue_sim["offline"]["refits"])
    naive = rescue_sim["policies"]["personalized"]["hit10"]
    shipped = sim["policies"]["personalized"]["hit10"]

    def mean(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs)

    assert mean(naive[1:first]) < mean(shipped[1:first]) - 0.02   # wrong priors hurt early
    assert final_third_mean(naive) > mean(naive[1:first]) + 0.03  # and the run heals
    assert final_third_mean(naive) > final_third_mean(sim["policies"]["population"]["hit10"])
    # The refit's own contribution is small: the never-refit twin lands nearby.
    assert abs(final_third_mean(naive)
               - final_third_mean(rescue_norefit_sim["policies"]["personalized"]["hit10"])) < 0.05
    # But the data does pull the wrong weights in the right direction.
    weights = rescue_sim["fit"]["weights"]
    assert weights["pass_"] < simulate.NAIVE_PRIORS["pass_"] - 0.15
    assert weights["seen_unmoved"] < 0


def test_policies_separate(sim):
    settled = {p: final_third_mean(m["hit10"]) for p, m in sim["policies"].items()}
    # The ordering that justifies the system: personalization clearly beats the
    # best uniform treatment, which itself clearly beats random and chronological
    # (the crowd skews, so ranking by it means something); the oracle bounds
    # everything from above.
    assert settled["personalized"] > settled["population"] + 0.06
    assert settled["personalized"] > settled["random"] + 0.08
    # Random is not a pure floor on hit-rate@10: it rotates fresh cards into the
    # top-10 while every uniform ranking pins the same already-acted-on cards
    # there. So population must beat it, but the margin grows with scale and is
    # asserted strictly, not generously, at this fixture's size.
    assert settled["population"] > settled["random"]
    assert settled["population"] > settled["chronological"] + 0.03
    assert settled["oracle"] >= settled["personalized"]


def test_engagement_rate_lifts(sim):
    settled = {p: final_third_mean(m["engagement"]) for p, m in sim["policies"].items()}
    assert settled["personalized"] > settled["population"] + 0.05


def test_adapts_to_interest_shift(shift_sim):
    # After the mid-sim taste shift the personalized ranker matches the crowd
    # ranking's exposure of the new topic within a school week.
    assert shift_sim["adaptation"]["matched"] is not None
    assert shift_sim["adaptation"]["matched"] <= 6


def test_fit_runs_and_beats_priors_in_sample(sim):
    fit = sim["fit"]
    assert fit, "the offline pass never refit despite enough pairs"
    info = fit["info"]
    assert info["n"] >= 300
    assert info["auc"] >= info["prior_auc"] - 0.02  # fitted at least matches the priors
    assert fit["weights"]["link"] > 0 > fit["weights"]["pass_"]  # signs survive the data


def test_rebuild_matches_incremental(sim):
    # The --check invariant, exercised through the simulation's full write path.
    assert sim["rebuild_max_difference"] < 1e-6


def test_left_open_tab_does_not_poison_a_taste():
    """Twin users, identical honest reactions; one also abandons cards on screen
    for an hour and a half. Their learned tastes must agree."""
    t0 = datetime(2026, 11, 2, tzinfo=timezone.utc)
    events = [
        type("E", (), {"id": i, "bag": bag})()
        for i, bag in enumerate([
            ["tech", "ai", "machine-learning"], ["arts", "jazz", "evening"],
            ["career", "career-fair", "free-food"], ["wellness", "yoga", "weekend"],
        ] * 5, start=1)
    ]
    weights = {"w": None}
    clean, messy = simulate.History(weights), simulate.History(weights)
    for i, event in enumerate(events):
        at = t0 + timedelta(hours=i)
        liked = "ai" in event.bag
        reaction = behave.Reaction(
            dwell_ms=12_000 if liked else 2_000,
            explicit="interested" if (liked and i % 2) else None,
            passed=not liked and i % 3 == 0,
        )
        clean.see(event, at, i % 10, reaction)
        messy.see(event, at, i % 10, reaction)
        # The messy twin walks away from a card now and then — different cards,
        # the way sessions actually end (stride 7 is coprime to the 4-topic
        # cycle, so the abandonments spread across topics instead of piling
        # ninety-minute dwells onto one yoga event, which no cap should excuse).
        if i % 7 == 3:
            messy.see(event, at, i % 10, behave.Reaction(dwell_ms=90 * 60_000))
    now = t0 + timedelta(days=1)
    taste_clean = clean.tastes(now, None).known()
    taste_messy = messy.tastes(now, None).known()
    top_clean = max(taste_clean, key=lambda t: taste_clean[t])
    top_messy = max(taste_messy, key=lambda t: taste_messy[t])
    assert top_clean == top_messy  # the loved topic still wins
    for tag in taste_clean:
        assert abs(taste_clean[tag] - taste_messy.get(tag, 0.0)) < 0.25, tag
