"""The scenarios the committed report is built from, shared by the regression
tests AT THE SAME SIZE AND SEED the report publishes, so what the tests pin down
is exactly what the reader sees. The three session fixtures together take about
half a minute; the per-test cases below them stay small."""
import json
import os

import pytest

from synth import simulate

# Keep in step with the CLI defaults in synth/__main__.py.
SIZE = dict(users_n=200, events_n=600, days=30, seed=7)


# The four scenarios cost minutes at report size. Locally, after `python -m synth
# simulate` has just written results/results.json for this exact size and seed,
# SYNTH_RESULTS=results/results.json lets the fixtures load those runs instead of
# repeating them; CI leaves it unset and simulates, so the tests still test the code.
_SAVED = None


def _saved(key: str):
    global _SAVED
    path = os.environ.get("SYNTH_RESULTS")
    if not path:
        return None
    if _SAVED is None:
        with open(path, encoding="utf-8") as fh:
            _SAVED = json.load(fh)
    run = _SAVED.get(key)
    cfg = (run or {}).get("config") or {}
    if run and (cfg.get("users"), cfg.get("events"), cfg.get("days"), cfg.get("seed")) == (
            SIZE["users_n"], SIZE["events_n"], SIZE["days"], SIZE["seed"]):
        return run
    return None


@pytest.fixture(scope="session")
def sim():
    """The learning scenario: no interest shift."""
    return _saved("learning") or simulate.run(shift=False, **SIZE)


@pytest.fixture(scope="session")
def shift_sim():
    """The adaptation scenario: most of the users shift to the same new topic mid-sim."""
    return _saved("shift") or simulate.run(shift=True, **SIZE)


@pytest.fixture(scope="session")
def robust_sim():
    """The wrong-beliefs scenario: the system seeded with a wrong crowd table,
    next to a static ranking that keeps that table forever."""
    return _saved("robustness") or simulate.run(shift=False, initial_population=simulate.WRONG_BELIEFS,
                                                policies=("personalized", "static"), **SIZE)


@pytest.fixture(scope="session")
def robust_right_sim(sim):
    """The robustness chart's right-start pair: the system and a static ranking,
    both seeded with the RIGHT beliefs (the learning run's settled crowd table)."""
    return _saved("robustness_right_reference") or simulate.run(
        shift=False, initial_population=sim["population_tastes_final"],
        policies=("personalized", "static"), **SIZE)
