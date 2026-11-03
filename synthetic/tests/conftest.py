"""The scenarios the committed report is built from, shared by the regression
tests AT THE SAME SIZE AND SEED the report publishes, so what the tests pin down
is exactly what the reader sees. The four session fixtures together take about
half a minute; the per-test cases below them stay small."""
import pytest

from synth import simulate

# Keep in step with the CLI defaults in synth/__main__.py.
SIZE = dict(users_n=200, events_n=600, days=14, seed=7)


@pytest.fixture(scope="session")
def sim():
    """The learning scenario: no interest shift."""
    return simulate.run(shift=False, **SIZE)


@pytest.fixture(scope="session")
def shift_sim():
    """The adaptation scenario: 30% of users shift tastes mid-sim."""
    return simulate.run(shift=True, **SIZE)


@pytest.fixture(scope="session")
def rescue_sim():
    """The wrong-priors scenario: personalized only, naive engagement priors."""
    return simulate.run(shift=False, engagement_priors=simulate.NAIVE_PRIORS,
                        policies=("personalized",), **SIZE)


@pytest.fixture(scope="session")
def rescue_norefit_sim():
    """The wrong-priors twin that never refits: isolates the refit's contribution."""
    return simulate.run(shift=False, refit=False, engagement_priors=simulate.NAIVE_PRIORS,
                        policies=("personalized",), **SIZE)
