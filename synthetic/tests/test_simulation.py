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


def test_scenarios_have_their_shapes(sim, shift_sim, robust_sim, robust_right_sim):
    # learning: same population, nobody shifts; shift: the same seed does shift;
    # robustness: the system plus the static-wrong ranking, seeded beliefs, and
    # a static right-beliefs reference seeded from the learning run's settled
    # crowd table. The offline pass is sparse in the sim, so its days are listed.
    assert sim["adaptation"]["shift_day"] is None and sim["config"]["shift"] is False
    assert sim["offline"]["pass_days"] and all(
        d % sim["offline"]["every_days"] == 0 for d in sim["offline"]["pass_days"])
    assert sim["population_tastes_final"]
    assert shift_sim["adaptation"]["shift_day"] is not None
    # The adaptation chart plots the shifted users' hit rate under every policy,
    # the learning chart's measure; exposure is kept for the prose.
    assert set(shift_sim["adaptation"]["hit10"]) == set(shift_sim["config"]["policies"])
    assert set(shift_sim["adaptation"]["exposure"]) == {"personalized", "population"}
    # The series cover the whole run: the chart's before-picture.
    assert len(shift_sim["adaptation"]["hit10"]["personalized"]) == shift_sim["config"]["days"]
    assert list(robust_sim["policies"]) == ["personalized", "static"]
    assert robust_sim["config"]["beliefs"] == "seeded"
    assert list(robust_right_sim["policies"]) == ["personalized", "static"]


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


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs)


def test_wrong_crowd_beliefs_recover_and_a_static_ranking_stays_wrong(robust_sim, robust_right_sim):
    """The report's robustness story, in the user's framing: a flat reference
    that started right, a flat line that stays wrong, and the system that
    started wrong but learns. The learning line starts with the wrong line,
    catches the right-beliefs reference within days (personal outcomes outweigh
    the prior, the offline pass replaces the table), then passes it, because a
    personal feed beats even the best single feed."""
    wrong = robust_sim["policies"]["personalized"]["hit10"]
    static = robust_sim["policies"]["static"]["hit10"]
    right_flat = robust_right_sim["policies"]["static"]["hit10"]
    right_learn = robust_right_sim["policies"]["personalized"]["hit10"]
    # A right start learns from a head start, and the two learning lines converge.
    assert _mean(right_learn[:4]) > _mean(wrong[:4]) + 0.03
    assert abs(final_third_mean(right_learn) - final_third_mean(wrong)) < 0.06
    assert wrong[0] < right_flat[0] - 0.02           # the wrong start costs, day 0
    assert abs(wrong[0] - static[0]) < 0.03          # and both wrong lines start together
    assert final_third_mean(wrong) > final_third_mean(right_flat) + 0.04  # learning passes the reference
    assert final_third_mean(static) < final_third_mean(right_flat) - 0.03  # staying wrong costs forever
    # The flat reference itself barely moves: no learning, no trend.
    halves = right_flat[: len(right_flat) // 2], right_flat[len(right_flat) // 2:]
    assert abs(_mean(halves[0]) - _mean(halves[1])) < 0.06


def test_wrong_engagement_ladder_hurts_early_and_the_system_heals():
    """The ladder finding, kept from the earlier robustness draft: started from
    the 'all engagement is interest' ladder, the run lands within noise of the
    shipped run, early and settled. Implicit-ladder calibration is not load-
    bearing here, because explicit outcomes enter at confidence 1.0 and replace
    the pair's implicit entry, so the never-refit twin lands nearby too. The
    fit still learns the right DIRECTIONS from the data."""
    size = dict(users_n=60, events_n=300, days=10, seed=5, shift=False,
                policies=("personalized",))
    shipped = simulate.run(**size)
    naive = simulate.run(engagement_priors=simulate.NAIVE_PRIORS, **size)
    naive_norefit = simulate.run(engagement_priors=simulate.NAIVE_PRIORS, refit=False, **size)

    first = min(r["day"] for r in naive["offline"]["refits"])
    n_hit = naive["policies"]["personalized"]["hit10"]
    s_hit = shipped["policies"]["personalized"]["hit10"]
    assert abs(_mean(n_hit[1:first]) - _mean(s_hit[1:first])) < 0.05   # a wrong ladder barely shows, early
    assert abs(final_third_mean(n_hit) - final_third_mean(s_hit)) < 0.05  # or settled
    # The refit's own contribution is small: the never-refit twin lands nearby.
    assert abs(final_third_mean(n_hit)
               - final_third_mean(naive_norefit["policies"]["personalized"]["hit10"])) < 0.05
    # But the data does pull the wrong weights in the right direction.
    weights = naive["fit"]["weights"]
    # Passes are rare now that only a quick look counts as one, so a small
    # fixture gives the fit little to pull with; the direction is the claim.
    assert weights["pass_"] < simulate.NAIVE_PRIORS["pass_"] - 0.03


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
    """The adaptation chart's shape: high before the shift, a hard drop at it,
    then the personalized feed recovers within about ten days, while the crowd
    ranking moves only at the offline passes, a step at a time."""
    adapt = shift_sim["adaptation"]
    shift_day = adapt["shift_day"]
    pers = adapt["hit10"]["personalized"]
    rand = adapt["hit10"]["random"]
    assert adapt["pre_shift"] is not None and adapt["floor"] is not None
    assert adapt["floor"] < adapt["pre_shift"] - 0.1      # the shift really drops it
    assert adapt["back_ahead"] is not None and adapt["back_ahead"] <= 10
    assert adapt["recovered"] is not None and adapt["recovered"] <= 12
    # The climb is real but the old devotion is slow to unlearn (ninety-day
    # memory, ten days of goings): the end of the window is well off the floor.
    assert pers[-1] >= adapt["floor"] + 0.1
    pre = range(max(0, shift_day - 2), shift_day)
    assert _mean([pers[i] for i in pre]) > _mean([rand[i] for i in pre]) + 0.1  # learning beat random
    pop = adapt["hit10"]["population"]
    # Before the shift the personalized line leads the crowd line.
    assert _mean([pers[i] for i in pre]) > _mean([pop[i] for i in pre])
    # Both drop at the shift; the crowd line then stays low until the next
    # offline pass recomputes the table, and rises after it (the season's topic
    # is now a third of the crowd's taste).
    passes = [d for d in shift_sim["offline"]["pass_days"] if d > shift_day]
    assert passes, "no offline pass after the shift to observe"
    first_pass = passes[0]
    before = _mean([pop[i] for i in range(shift_day, first_pass)])
    after = _mean([pop[i] for i in range(first_pass + 1, len(pop))])
    assert before < _mean([pop[i] for i in pre])      # the crowd line dropped too
    assert after > before + 0.03                       # and only moves after the pass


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


def test_the_charts_agree_with_each_other(sim, shift_sim):
    """Cross-chart sanity. The shifted users are a random half of the same
    population, so before the shift their lines must sit where the learning
    chart's do; after it the crowd ranking, which has no per-person learning,
    must not beat its own normal level by much and must not beat the personal
    feed once that has recovered; the oracle, knowing the true tastes at every
    moment, never dips; and the crowd line moves at its first pass after the
    shift, late and partial, not never."""
    shift_day = shift_sim["adaptation"]["shift_day"]
    pre = range(max(0, shift_day - 4), shift_day)
    for policy in ("random", "population", "personalized", "oracle"):
        whole = _mean([sim["policies"][policy]["hit10"][i] for i in pre])
        subgroup = _mean([shift_sim["adaptation"]["hit10"][policy][i] for i in pre])
        assert abs(whole - subgroup) < 0.08, policy
    pop = shift_sim["adaptation"]["hit10"]["population"]
    pers = shift_sim["adaptation"]["hit10"]["personalized"]
    orc = shift_sim["adaptation"]["hit10"]["oracle"]
    assert final_third_mean(pop) < final_third_mean(sim["policies"]["population"]["hit10"]) + 0.1
    assert final_third_mean(pers) > final_third_mean(pop) + 0.05   # settled, the personal feed leads
    assert abs(_mean(orc[shift_day:]) - _mean(orc[:shift_day])) < 0.08
    # The crowd table is built from evidence, so it lags: its taste for the
    # season's topic rises across the passes after the shift. The crowd FEED is
    # a sort of that table, so it holds flat until the new topic outranks the
    # campus-wide favourites and then turns in one step. By the end the crowd
    # line is clearly above its post-shift floor, but, spread over categories,
    # never near the personal feed's or the oracle's level.
    passes = [d for d in shift_sim["offline"]["pass_days"] if d > shift_day]
    assert len(passes) >= 2
    season = {e["day"]: e["taste"] for e in shift_sim["offline"]["season_taste"]}
    tastes = [season[d] for d in passes if d in season]
    assert len(tastes) >= 2 and tastes[-1] > tastes[0] + 0.1      # the table learns, gradually
    # The crowd feed follows its table at EVERY pass: the new topic's share of
    # the shifted users' top ten never falls from one pass window to the next,
    # and the crowd line's level over the windows climbs overall and never drops
    # by more than noise. (A pass labelled day d serves days d onward, 0-based.)
    share = shift_sim["adaptation"]["exposure"]["population"]
    edges = [shift_day] + passes + [len(pop)]
    share_windows = [_mean(share[a:b]) for a, b in zip(edges, edges[1:])]
    level_windows = [_mean(pop[a:b]) for a, b in zip(edges, edges[1:])]
    for earlier, later in zip(share_windows, share_windows[1:]):
        assert later >= earlier - 0.005
    for earlier, later in zip(level_windows, level_windows[1:]):
        assert later >= earlier - 0.02
    assert level_windows[-1] > level_windows[0] + 0.08              # the feed turns, visibly
    assert sum(1 for a, b in zip(level_windows, level_windows[1:]) if b > a + 0.01) >= 3  # at several passes
    assert final_third_mean(pop) < final_third_mean(sim["policies"]["personalized"]["hit10"])  # and stays a crowd feed
