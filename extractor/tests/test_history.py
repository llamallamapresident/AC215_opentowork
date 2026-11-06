"""history.py: the per-target run log and the anomaly rule."""
from types import SimpleNamespace

import pytest

import config
import history

URL = "https://example.harvard.edu/events"


def row(accepted, rejected=0, candidates=None, status="ok", method="llm", url=URL):
    return {"run_id": "r", "url": url, "status": status, "method": method,
            "candidates": accepted + rejected if candidates is None else candidates,
            "accepted": accepted, "rejected": rejected}


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    for name, value in (("HISTORY_WINDOW", 5), ("HISTORY_MIN_RUNS", 3), ("ANOMALY_DROP", 0.5),
                        ("ANOMALY_MIN_BASELINE", 5), ("ANOMALY_REJECT_SPIKE", 0.3)):
        monkeypatch.setattr(config, name, value)


def test_steady_source_is_not_flagged():
    assert history.assess([row(40), row(42), row(38), row(41)]) is None


def test_too_little_history_is_never_flagged():
    assert history.assess([row(40), row(41), row(0)]) is None      # 2 earlier runs < 3


def test_sharp_drop_is_flagged():
    found = history.assess([row(40), row(42), row(38), row(12)], "harvard_ocs")
    assert found is not None and found.source_id == "harvard_ocs"
    assert "fell to 12 from a usual 40" in found.summary()
    assert found.baseline["accepted"] == 40


def test_drop_from_a_tiny_baseline_is_noise():
    assert history.assess([row(3), row(4), row(3), row(1)]) is None


def test_rejection_spike_is_flagged():
    found = history.assess([row(20, 2), row(20, 1), row(20, 2), row(20, 30)])
    assert found is not None and "rejection rate rose to 60%" in found.summary()


def test_failure_after_successes_is_flagged():
    found = history.assess([row(10), row(10), row(10), row(0, status="failed", method=None)])
    assert found is not None and "failed" in found.summary()


def test_skipped_runs_are_ignored():
    rows = [row(10), row(10), row(10), row(0, status="skipped"), row(10)]
    assert history.assess(rows) is None
    assert history.assess(rows[:4]) is None     # latest skipped: judged on the run before it


def test_method_change_is_flagged():
    found = history.assess([row(10, method="jsonld")] * 3 + [row(10, method="llm")])
    assert found is not None and "from jsonld to llm" in found.summary()


def test_record_run_keeps_each_url_apart(tmp_path):
    other = "https://example.harvard.edu/other"

    def result(url, accepted):
        return SimpleNamespace(source_id="multi", url=url, status="ok", method="llm",
                               candidates=accepted, accepted=accepted, rejected=0)

    for _ in range(3):
        assert history.record_run(tmp_path, "r", [result(URL, 40), result(other, 2)]) == []
    # A collapse on one page is judged against that page's own past, not the other's.
    found = history.record_run(tmp_path, "r", [result(URL, 5), result(other, 2)])
    assert [a.latest["url"] for a in found] == [URL]
    assert len(history.load(tmp_path, "multi")) == 8


def test_missing_or_damaged_history_is_empty(tmp_path):
    assert history.load(tmp_path, "nothing") == []
    path = tmp_path / "history" / "x.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"accepted": 1}\nnot json\n', encoding="utf-8")
    assert history.load(tmp_path, "x") == [{"accepted": 1}]
