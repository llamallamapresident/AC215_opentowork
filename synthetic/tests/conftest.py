"""The scenarios the committed report is built from, shared by the regression
tests AT THE SAME SIZE AND SEED the report publishes, so what the tests pin down
is exactly what the reader sees. The three session fixtures together take about
half a minute; the per-test cases below them stay small."""
import pytest

from synth import simulate

# Keep in step with the CLI defaults in synth/__main__.py.
SIZE = dict(users_n=200, events_n=600, days=21, seed=7)


@pytest.fixture(scope="session")
def sim():
    """The learning scenario: no interest shift."""
    return simulate.run(shift=False, **SIZE)


@pytest.fixture(scope="session")
def shift_sim():
    """The adaptation scenario: half the users shift to the same new topic mid-sim."""
    return simulate.run(shift=True, **SIZE)


@pytest.fixture(scope="session")
def robust_sim():
    """The wrong-beliefs scenario: the system seeded with a wrong crowd table,
    next to a static ranking that keeps that table forever."""
    return simulate.run(shift=False, initial_population=simulate.WRONG_BELIEFS,
                        policies=("personalized", "static"), **SIZE)


@pytest.fixture(scope="session")
def robust_right_sim(sim):
    """The robustness chart's right-start pair: the system and a static ranking,
    both seeded with the RIGHT beliefs (the learning run's settled crowd table)."""
    return simulate.run(shift=False, initial_population=sim["population_tastes_final"],
                        policies=("personalized", "static"), **SIZE)
