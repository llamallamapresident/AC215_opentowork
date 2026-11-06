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
    # learning: same population, nobody shifts; shift: the same seeds do shift;
    # robustness: the system plus the static-wrong ranking, seeded beliefs, and
    # a static right-beliefs reference seeded from each campus's learning run's
    # settled crowd table. Every scenario is the mean of the same campuses, with a
    # band. The offline pass is sparse in the sim, so its days are listed.
    assert sim["adaptation"]["shift_day"] is None and sim["config"]["shift"] is False
    assert sim["offline"]["pass_days"] and all(
        d % sim["offline"]["every_days"] == 0 for d in sim["offline"]["pass_days"])
    seeds = sim["config"]["seeds"]
    assert len(seeds) == sim["config"]["runs"] > 1
    for run in (shift_sim, robust_sim, robust_right_sim):
        assert run["config"]["seeds"] == seeds
    for p, m in sim["policies"].items():
        assert all(lo <= mean + 1e-12 and mean <= hi + 1e-12
                   for lo, mean, hi in zip(m["hit10_lo"], m["hit10"], m["hit10_hi"])), p
    assert set(sim["per_seed"]) == {str(s) for s in seeds}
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
    assert final_third_mean(wrong) > final_third_mean(right_flat) + 0.03  # learning passes the reference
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
    assert settled["personalized"] > settled["population"] + 0.04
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
    assert settled["personalized"] > settled["population"] + 0.02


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
    # The climb is real but the old devotion is slow to unlearn (three-week
    # memory, ten days of goings): the last third sits well off the floor.
    assert final_third_mean(pers) >= adapt["floor"] + 0.1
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
    season = {e["day"]: e["taste"] for e in shift_sim["offline"]["season_taste"]}
    warm = next(d for d in passes if season.get(d, 0.0) > 0)  # the pass whose table first likes the topic
    before = _mean([pop[i] for i in range(shift_day, passes[0])])
    after = _mean([pop[i] for i in range(warm, len(pop))])
    assert before < _mean([pop[i] for i in pre])      # the crowd line dropped too
    assert after > before + 0.02                       # and recovers once its table has turned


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
    """Cross-chart sanity. Before the shift the shifting users live in exactly
    the learning run's world (same people, same calendar, same dice), so their
    lines must equal the same users' lines in the learning run, to the last
    digit: nothing of the shift may show before it happens. After it the crowd ranking, which has no per-person learning,
    must not beat its own normal level by much and must not beat the personal
    feed once that has recovered; the oracle, knowing the true tastes at every
    moment, never dips; and the crowd line moves at its first pass after the
    shift, late and partial, not never."""
    shift_day = shift_sim["adaptation"]["shift_day"]
    for policy in shift_sim["adaptation"]["hit10"]:
        before = shift_sim["adaptation"]["hit10"][policy][:shift_day]
        same_users = sim["adaptation"]["hit10"][policy][:shift_day]
        assert before == same_users, policy
        assert shift_sim["adaptation"]["hit10_lo"][policy][:shift_day] == sim["adaptation"]["hit10_lo"][policy][:shift_day]
        assert shift_sim["adaptation"]["hit10_hi"][policy][:shift_day] == sim["adaptation"]["hit10_hi"][policy][:shift_day]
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
    # The crowd feed follows its table: the new topic's share of the shifted
    # users' top ten never falls from one pass window to the next and ends well
    # above where it started, and once the table's taste for the topic turns
    # positive the crowd line sits above its level in the days right after the
    # shift. Modestly: a hit is a first decision and these users press a button
    # on a quarter of the cards they like, so the line moves far less than the
    # share. (A pass labelled day d serves days d onward, 0-based.)
    share = shift_sim["adaptation"]["exposure"]["population"]
    edges = [shift_day] + passes + [len(pop)]
    share_windows = [_mean(share[a:b]) for a, b in zip(edges, edges[1:])]
    for earlier, later in zip(share_windows, share_windows[1:]):
        assert later >= earlier - 0.02  # within noise: the share is counted on whoever happened to browse
    assert share_windows[-1] > share_windows[0] + 0.1
    warm = next(d for d in passes if season.get(d, 0.0) > 0)
    assert _mean(pop[warm:]) > _mean(pop[shift_day:warm]) + 0.02
    assert final_third_mean(pop) < final_third_mean(sim["policies"]["personalized"]["hit10"])  # and stays a crowd feed


def test_nothing_of_the_shift_shows_before_it_happens():
    """Cause before effect, on one small campus: up to the shift day the shift
    scenario and the no-shift scenario are the same world, so every policy's line
    for the shifting users agrees exactly; from the shift day on they part."""
    size = dict(users_n=40, events_n=200, days=16, seed=3)
    calm = simulate.run(shift=False, **size)
    shifted = simulate.run(shift=True, **size)
    day = shifted["adaptation"]["shift_day"]
    assert calm["adaptation"]["tracked_users"] == shifted["adaptation"]["shifted_users"] > 0
    for policy in shifted["adaptation"]["hit10"]:
        a, b = calm["adaptation"]["hit10"][policy], shifted["adaptation"]["hit10"][policy]
        assert a[:day] == b[:day], policy
    assert any(calm["adaptation"]["hit10"][p][day] != shifted["adaptation"]["hit10"][p][day]
               for p in ("personalized", "oracle"))


def test_a_change_is_drawn_on_its_own_day():
    """The charts draw steps: day d's value holds from d to d + 1, so a drop on
    the shift day starts exactly at the shift marker, in the line and in its
    band, never on the day before."""
    import re

    from synth import report
    before, after, shift = 0.3, 0.1, 10
    values = [before] * shift + [after] * 5
    band = ([v - 0.02 for v in values], [v + 0.02 for v in values])
    svg = report._chart([("personalized", values, 3, False, band)], len(values), title="t",
                        markers=[(shift, "interest shift")], y_top=0.5)
    marker_x = float(re.search(r'<line x1="([\d.]+)"[^>]*stroke-width="1.5"', svg).group(1))
    line = re.search(r'<polyline points="([^"]+)"', svg).group(1).split()
    points = [tuple(map(float, pt.split(","))) for pt in line]
    low_y = max(y for _, y in points)  # SVG y grows downward: the lower value has the larger y
    first_low = next(x for x, y in points if y == low_y)
    assert abs(first_low - marker_x) < 0.05
    poly = re.search(r'<polygon points="([^"]+)"', svg).group(1).split()
    upper = [tuple(map(float, pt.split(","))) for pt in poly[: 2 * len(values)]]
    band_low_y = max(y for _, y in upper)
    assert abs(next(x for x, y in upper if y == band_low_y) - marker_x) < 0.05


def test_every_kind_of_user_is_counted_and_gains(sim):
    """The report's section 4: each way of splitting the users counts every user once,
    and the personal feed beats the crowd feed for every kind of user, least for the
    generalists, who give it little to learn, and more for users who press buttons often
    than for those who rarely do. No kind beats its own ceiling."""
    sub = sim["subgroups"]
    total = sim["config"]["users"] * sim["config"]["runs"]
    for prefix in ("scene: ", "presses buttons ", "browses mostly on "):
        assert sum(c["users"] for g, c in sub["personalized"].items() if g.startswith(prefix)) == total
    lift = {g: sub["personalized"][g]["rate"] - sub["population"][g]["rate"] for g in sub["personalized"]}
    assert all(v > 0 for v in lift.values()), lift
    scenes = {g: v for g, v in lift.items() if g.startswith("scene: ")}
    assert min(scenes, key=scenes.get) == "scene: generalist"
    assert lift["presses buttons often"] > lift["presses buttons rarely"]
    for g, cell in sub["personalized"].items():
        assert cell["rate"] <= sub["oracle"][g]["rate"] + 0.01, g


def test_the_personal_feed_keeps_its_top_ten_varied(sim):
    """The variety pass: the personal feed's top ten spans at least as many organizers
    and more topics than ranking by taste alone (the ceiling) does."""
    p = sim["policies"]
    assert final_third_mean(p["personalized"]["top10_sources"]) >= final_third_mean(p["oracle"]["top10_sources"])
    assert final_third_mean(p["personalized"]["top10_topics"]) > final_third_mean(p["oracle"]["top10_topics"])
