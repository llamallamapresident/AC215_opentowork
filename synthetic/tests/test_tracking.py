"""Experiment tracking (synth/tracking.py), against a fake wandb module: no account,
no network, and the optional extra need not be installed. Reads the committed
results/results.json, so no simulation runs here."""
import json
import sys
import types
from pathlib import Path

import pytest

from synth import tracking

RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"


@pytest.fixture(scope="module")
def results():
    return json.loads((RESULTS_DIR / "results.json").read_text(encoding="utf-8"))


@pytest.fixture
def no_key(monkeypatch):
    for name in ("WANDB_API_KEY", "WANDB_API_KEY_SECRET", "WANDB_MODE"):
        monkeypatch.delenv(name, raising=False)


class FakeRun:
    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.rows, self.summary, self.artifacts = [], {}, []  # a dict has the .update the code calls
        self.finished = False
        self.url = "https://wandb.example/run/1"

    def define_metric(self, *args, **kwargs):
        pass

    def log(self, row):
        self.rows.append(row)

    def log_artifact(self, artifact):
        self.artifacts.append(artifact)

    def finish(self):
        self.finished = True


class FakeArtifact:
    def __init__(self, name, type, metadata=None):
        self.name, self.type, self.metadata, self.files = name, type, metadata, []

    def add_file(self, path):
        self.files.append(Path(path).name)


@pytest.fixture
def fake_wandb(monkeypatch):
    runs = []

    def init(**kwargs):
        runs.append(FakeRun(**kwargs))
        return runs[-1]

    module = types.SimpleNamespace(init=init, Artifact=FakeArtifact, Html=lambda text: ("html", len(text)))
    monkeypatch.setitem(sys.modules, "wandb", module)
    return runs


def test_off_without_a_key(no_key, fake_wandb, results):
    assert tracking.log_run(results, RESULTS_DIR) is None
    assert fake_wandb == []


def test_disabled_mode_wins_over_a_key(no_key, monkeypatch, fake_wandb, results):
    monkeypatch.setenv("WANDB_API_KEY", "k")
    monkeypatch.setenv("WANDB_MODE", "disabled")
    assert tracking.log_run(results, RESULTS_DIR) is None
    assert fake_wandb == []


def test_missing_package_warns_and_continues(no_key, monkeypatch, results, capsys):
    monkeypatch.setenv("WANDB_API_KEY", "k")
    monkeypatch.setitem(sys.modules, "wandb", None)  # makes `import wandb` raise ImportError
    assert tracking.log_run(results, RESULTS_DIR) is None
    assert "not installed" in capsys.readouterr().err


def test_logs_config_history_summary_and_files(no_key, monkeypatch, fake_wandb, results):
    monkeypatch.setenv("WANDB_API_KEY", "k")
    monkeypatch.setenv("WANDB_ENTITY", "team")
    monkeypatch.setenv("GIT_COMMIT", "abc1234")
    url = tracking.log_run(results, RESULTS_DIR, extra_summary={"gate/passed": True}, job_type="evaluate")

    run = fake_wandb[0]
    assert url == run.url and run.finished
    assert run.init_kwargs["project"] == "yardbird" and run.init_kwargs["entity"] == "team"
    assert run.init_kwargs["job_type"] == "evaluate"
    config = run.init_kwargs["config"]
    assert config["git_commit"] == "abc1234" and config["days"] == results["learning"]["config"]["days"]

    days = results["learning"]["config"]["days"]
    daily = [r for r in run.rows if not any(k.startswith("charts/") for k in r)]
    assert [r["day"] for r in daily] == list(range(1, days + 1))
    assert {"hit10/personalized", "hit10/population", "engagement/random"} <= set(daily[-1])

    assert run.summary["gate/passed"] is True
    assert run.summary["fit/auc"] == results["learning"]["fit"]["info"]["auc"]
    assert "lift/over_population" in run.summary

    artifact = run.artifacts[0]
    assert "results.json" in artifact.files and "report.md" in artifact.files
    assert artifact.metadata["git_commit"] == "abc1234"


def test_summary_lift_matches_the_headline(results):
    head = results["learning"]["headline"]
    s = tracking.summarize(results)
    expected = head["personalized"]["hit10"] / head["population"]["hit10"] - 1.0
    assert s["lift/over_population"] == pytest.approx(expected, abs=1e-4)
    assert s["headline/oracle/hit10"] == head["oracle"]["hit10"]
    assert set(results["learning"]["fit"]["weights"]) == {
        k.removeprefix("fit/weight/") for k in s if k.startswith("fit/weight/")}


def test_secret_manager_failure_is_a_warning(no_key, monkeypatch, capsys):
    monkeypatch.setenv("WANDB_API_KEY_SECRET", "projects/p/secrets/s/versions/latest")

    def boom(*args, **kwargs):
        raise OSError("no metadata server")

    monkeypatch.setattr(tracking.urllib.request, "urlopen", boom)
    assert tracking.api_key() is None
    assert "not logging" in capsys.readouterr().err
