"""The scenarios the committed report is built from, shared by the regression
tests AT THE SAME SIZE AND SEEDS the report publishes, so what the tests pin down
is exactly what the reader sees: every scenario on eight campuses (seeds 7 to 14),
combined into the per-day mean and the lowest-to-highest band (synth/batch.py).

The campuses run in parallel on every core (SYNTH_WORKERS overrides), a couple of
minutes on a laptop and longer on a small CI runner. Locally, after
`python -m synth simulate` has just written results/results.json for this exact
size and seeds, SYNTH_RESULTS=results/results.json lets the fixtures load those
runs instead of repeating them; CI leaves it unset and simulates, so the tests
still test the code. The per-test cases below the fixtures stay small."""
import json
import os

import pytest

from synth import batch

# Keep in step with the CLI defaults in synth/__main__.py.
SIZE = dict(users_n=200, events_n=600, days=30)
SEEDS = batch.SEEDS
FIRST_SEED = batch.FIRST_SEED


def _saved():
    path = os.environ.get("SYNTH_RESULTS")
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        saved = json.load(fh)
    want = list(range(FIRST_SEED, FIRST_SEED + SEEDS))
    for key in ("learning", "shift", "robustness", "robustness_right_reference"):
        cfg = (saved.get(key) or {}).get("config") or {}
        if (cfg.get("users"), cfg.get("events"), cfg.get("days"), cfg.get("seeds")) != (
                SIZE["users_n"], SIZE["events_n"], SIZE["days"], want):
            return None
    return saved


@pytest.fixture(scope="session")
def scenarios():
    return _saved() or batch.run_all(SIZE, seeds=SEEDS, first_seed=FIRST_SEED)


@pytest.fixture(scope="session")
def sim(scenarios):
    """The learning scenario: no interest shift."""
    return scenarios["learning"]


@pytest.fixture(scope="session")
def shift_sim(scenarios):
    """The adaptation scenario: most of the users shift to the same new topic mid-run."""
    return scenarios["shift"]


@pytest.fixture(scope="session")
def robust_sim(scenarios):
    """The wrong-beliefs scenario: the system seeded with a wrong crowd table,
    next to a static ranking that keeps that table forever."""
    return scenarios["robustness"]


@pytest.fixture(scope="session")
def robust_right_sim(scenarios):
    """The robustness chart's right-start pair: the system and a static ranking,
    both seeded with each campus's RIGHT beliefs (its learning run's settled table)."""
    return scenarios["robustness_right_reference"]
