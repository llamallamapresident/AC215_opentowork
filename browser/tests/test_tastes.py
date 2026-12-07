"""What a reviewer's decisions do to the scores."""
import tastes
from conftest import candidate


def test_an_unjudged_term_scores_zero_not_minus_one():
    """A region nobody has looked at is unknown, not disliked: exploration
    depends on the difference."""
    assert tastes.score({}, "region:catalonia") == 0.0


def test_one_accept_moves_a_term_only_a_little():
    counts = tastes.record({}, candidate("https://a.edu/events"), accepted=True)
    assert 0.3 < tastes.score(counts, "region:massachusetts") < 0.4


def test_ten_accepts_move_it_most_of_the_way():
    counts = {}
    for i in range(10):
        tastes.record(counts, candidate(f"https://a{i}.edu/events"), accepted=True)
    assert tastes.score(counts, "region:massachusetts") > 0.8


def test_a_single_reject_does_not_turn_a_region_off():
    """Nine kept and one refused is still a region worth asking about."""
    counts = {}
    for i in range(9):
        tastes.record(counts, candidate(f"https://a{i}.edu/e"), accepted=True)
    tastes.record(counts, candidate("https://b.edu/e"), accepted=False)
    assert tastes.score(counts, "region:massachusetts") > 0.5


def test_a_term_judged_once_is_not_yet_a_preference():
    counts = tastes.record({}, candidate("https://a.edu/e"), accepted=True)
    prefer, avoid = tastes.preferences(counts)
    assert prefer == [] and avoid == []


def test_the_reviewers_lean_becomes_prefer_and_avoid():
    """The worked example: keep Massachusetts, refuse California."""
    counts = {}
    for i in range(9):
        tastes.record(counts, candidate(f"https://m{i}.edu/e", region="massachusetts"), True)
    for i in range(10):
        tastes.record(counts, candidate(f"https://c{i}.edu/e", region="california"), False)

    prefer, avoid = tastes.preferences(counts)
    assert "region:massachusetts" in prefer
    assert "region:california" in avoid


def test_phrase_reads_as_english():
    assert tastes.phrase(["region:massachusetts"]) == "massachusetts (region)"
