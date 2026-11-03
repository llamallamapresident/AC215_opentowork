"""One medium simulation shared by the regression tests: big enough that the
policies separate, small enough to run in well under a minute."""
import pytest

from synth import simulate


@pytest.fixture(scope="session")
def sim():
    return simulate.run(users_n=36, events_n=280, days=12, seed=7)
