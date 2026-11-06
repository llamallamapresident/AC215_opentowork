"""Many campuses at once: every scenario on several seeds, in parallel, combined.

One seed is one campus: its own students, its own calendar, its own dice. A single
campus's daily line wobbles by a point or so, mostly because of which events its
calendar happens to hold that day, and a bigger campus on the same calendar wobbles
just as much (measured 2026-11-05: 800 users on one seed were no smoother than
200). Averaging several campuses cancels it, and the spread between them is the
honest uncertainty of a number. So the report runs every scenario on `seeds`
seeds (default eight, consecutive from `first_seed`) and charts the per-day mean
with a band from the lowest campus to the highest.

The shift day and the offline-pass days are the same on every campus, so a step
that happens at a pass or at the shift stays a step in the mean.

    run_all(size, seeds=8, first_seed=7)  -> {"learning", "shift", "robustness",
                                              "robustness_right_reference"}

Each value has the shape of one `simulate.run` result, its series replaced by the
mean over seeds, plus `*_lo` / `*_hi` bands for the hit rates the charts draw.
"""
from __future__ import annotations

import copy
import os
from multiprocessing import Pool

from . import simulate

SEEDS = 8
FIRST_SEED = 7


def _job(args: tuple) -> tuple:
    """One (scenario, seed) run; top level so a worker process can import it."""
    kind, seed, size, initial = args
    if kind == "learning":
        return kind, seed, simulate.run(shift=False, seed=seed, **size)
    if kind == "shift":
        return kind, seed, simulate.run(shift=True, seed=seed, **size)
    if kind == "robustness":
        return kind, seed, simulate.run(shift=False, seed=seed, initial_population=simulate.WRONG_BELIEFS,
                                        policies=("personalized", "static"), **size)
    if kind == "robustness_right_reference":
        # The right start is this campus's own settled crowd table, from its learning run.
        return kind, seed, simulate.run(shift=False, seed=seed, initial_population=initial,
                                        policies=("personalized", "static"), **size)
    raise ValueError(kind)


def _map(jobs: list[tuple], workers: int) -> list[tuple]:
    if workers <= 1 or len(jobs) <= 1:
        return [_job(j) for j in jobs]
    with Pool(min(workers, len(jobs))) as pool:
        return pool.map(_job, jobs)


def workers_default() -> int:
    env = os.environ.get("SYNTH_WORKERS")
    return int(env) if env else (os.cpu_count() or 1)


def run_all(size: dict, seeds: int = SEEDS, first_seed: int = FIRST_SEED, workers: int | None = None) -> dict:
    """Every scenario on every seed, combined. `size` is users_n, events_n, days."""
    workers = workers_default() if workers is None else workers
    seed_list = list(range(first_seed, first_seed + seeds))
    first = _map([(kind, s, size, None) for s in seed_list
                  for kind in ("learning", "shift", "robustness")], workers)
    runs: dict[str, dict[int, dict]] = {}
    for kind, seed, result in first:
        runs.setdefault(kind, {})[seed] = result
    second = _map([("robustness_right_reference", s, size, runs["learning"][s]["population_tastes_final"])
                   for s in seed_list], workers)
    for kind, seed, result in second:
        runs.setdefault(kind, {})[seed] = result
    return {kind: combine([by_seed[s] for s in seed_list]) for kind, by_seed in runs.items()}


def _mean(values: list) -> float | None:
    xs = [v for v in values if v is not None]
    return sum(xs) / len(xs) if xs else None


def _per_day(series: list[list], fn) -> list:
    days = max(len(s) for s in series)
    return [fn([s[d] for s in series if d < len(s)]) for d in range(days)]


def _lo(values: list) -> float | None:
    xs = [v for v in values if v is not None]
    return min(xs) if xs else None


def _hi(values: list) -> float | None:
    xs = [v for v in values if v is not None]
    return max(xs) if xs else None


def combine(runs: list[dict]) -> dict:
    """Several seeds' results for one scenario -> one result of the same shape:
    each daily series is the mean over seeds, the hit rates also get their lowest
    and highest seed per day (`hit10_lo`, `hit10_hi`), counts and fits are
    averaged, milestones are recomputed from the mean series, and `per_seed`
    keeps each campus's settled numbers for the report."""
    from .metrics import final_third_mean

    out = copy.deepcopy(runs[0])
    out.pop("population_tastes_final", None)
    cfg = out["config"]
    cfg["seeds"] = [r["config"]["seed"] for r in runs]
    cfg["seed"] = cfg["seeds"][0]
    cfg["runs"] = len(runs)

    for p, m in out["policies"].items():
        for metric in list(m):
            m[metric] = _per_day([r["policies"][p][metric] for r in runs], _mean)
        m["hit10_lo"] = _per_day([r["policies"][p]["hit10"] for r in runs], _lo)
        m["hit10_hi"] = _per_day([r["policies"][p]["hit10"] for r in runs], _hi)

    adapt = out["adaptation"]
    for key in ("shifted_users", "tracked_users"):
        adapt[key] = round(_mean([r["adaptation"][key] for r in runs]))
    for p in list(adapt["hit10"]):
        series = [r["adaptation"]["hit10"][p] for r in runs]
        adapt["hit10"][p] = _per_day(series, _mean)
        adapt.setdefault("hit10_lo", {})[p] = _per_day(series, _lo)
        adapt.setdefault("hit10_hi", {})[p] = _per_day(series, _hi)
    for p in list(adapt["exposure"]):
        adapt["exposure"][p] = _per_day([r["adaptation"]["exposure"][p] for r in runs], _mean)
    for key in ("back_ahead", "recovered", "pre_shift", "floor"):
        adapt.pop(key, None)
    adapt.update(simulate._days_to_adapt(adapt))

    season: dict[int, list] = {}
    for r in runs:
        for e in r["offline"]["season_taste"]:
            season.setdefault(e["day"], []).append(e["taste"])
    out["offline"]["season_taste"] = [{"day": d, "taste": round(_mean(v), 3)} for d, v in sorted(season.items())]

    fits = [r["fit"] for r in runs if r.get("fit")]
    if fits:
        weights = {k: round(_mean([f["weights"][k] for f in fits]), 6) for k in fits[0]["weights"]}
        info = {k: _mean([f["info"][k] for f in fits if f["info"].get(k) is not None])
                for k in ("n", "positives", "auc", "prior_auc")}
        info = {k: (round(v) if k in ("n", "positives") else round(v, 4)) if v is not None else None
                for k, v in info.items()}
        info["day"] = max(f["info"].get("day", 0) for f in fits)
        info["kept_priors"] = False
        out["fit"] = {"weights": weights, "info": info, "priors": fits[0]["priors"], "campuses": len(fits)}

    if any("rebuild_max_difference" in r for r in runs):
        out["rebuild_max_difference"] = max(r.get("rebuild_max_difference", 0.0) for r in runs)

    # Subgroups pooled across campuses (hits over slots), with each campus's own rate
    # kept for the spread between campuses.
    pooled: dict[str, dict[str, dict]] = {}
    for r in runs:
        for policy, groups in (r.get("subgroups") or {}).items():
            for g, cell in groups.items():
                acc = pooled.setdefault(policy, {}).setdefault(
                    g, {"hits": 0.0, "slots": 0, "users": 0, "campus_rates": []})
                acc["hits"] += cell["hits"]
                acc["slots"] += cell["slots"]
                acc["users"] += cell["users"]
                if cell["slots"]:
                    acc["campus_rates"].append(cell["hits"] / cell["slots"])
    for groups in pooled.values():
        for acc in groups.values():
            acc["rate"] = acc["hits"] / acc["slots"] if acc["slots"] else None
            rates = acc.pop("campus_rates")
            acc["lo"], acc["hi"] = (min(rates), max(rates)) if rates else (None, None)
    out["subgroups"] = pooled

    out["per_seed"] = {
        str(r["config"]["seed"]): {p: final_third_mean(r["policies"][p]["hit10"]) for p in r["policies"]}
        for r in runs
    }
    return out
