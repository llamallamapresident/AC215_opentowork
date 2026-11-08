"""The pipeline's gate and publish step (synth/evaluate.py, `synth evaluate` and
`synth publish`), on the committed results/results.json: no simulation runs."""
import copy
import json
from pathlib import Path

import pytest

from synth import evaluate
from synth.__main__ import main

RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"


@pytest.fixture(scope="module")
def results():
    return json.loads((RESULTS_DIR / "results.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_tracking(monkeypatch):
    monkeypatch.setenv("WANDB_MODE", "disabled")


def _check(verdict, name):
    return next(c for c in verdict["checks"] if c["name"] == name)


def test_the_committed_run_passes(results):
    verdict = evaluate.gate(results)
    assert verdict["passed"], verdict["checks"]
    assert {c["name"] for c in verdict["checks"]} == {
        "beats_population", "beats_chronological", "fit_no_worse_than_priors", "totals_rebuild"}


def test_a_lift_below_the_bar_fails(results):
    lift = evaluate.gate(results)["summary"]["lift/over_population"]
    verdict = evaluate.gate(results, min_lift=lift + 0.01)
    assert not verdict["passed"]
    assert not _check(verdict, "beats_population")["passed"]


def test_a_fit_worse_than_the_priors_fails(results):
    worse = copy.deepcopy(results)
    info = worse["learning"]["fit"]["info"]
    info["auc"] = info["prior_auc"] - 0.05
    assert not _check(evaluate.gate(worse), "fit_no_worse_than_priors")["passed"]


def test_no_refit_keeps_the_priors_and_passes(results):
    unfitted = copy.deepcopy(results)
    unfitted["learning"]["fit"] = {}
    check = _check(evaluate.gate(unfitted), "fit_no_worse_than_priors")
    assert check["passed"] and "priors stay" in check["note"]


def test_a_broken_rebuild_fails(results):
    broken = copy.deepcopy(results)
    broken["learning"]["rebuild_max_difference"] = 0.5
    assert not _check(evaluate.gate(broken), "totals_rebuild")["passed"]


def test_evaluate_cli_writes_the_branch_value(tmp_path):
    passed, gate = tmp_path / "passed", tmp_path / "gate.json"
    assert main(["evaluate", "--results", str(RESULTS_DIR), "--passed-out", str(passed),
                 "--gate-out", str(gate)]) == 0
    assert passed.read_text() == "true"
    assert json.loads(gate.read_text())["passed"] is True


def test_evaluate_cli_fails_locally_but_not_in_the_pipeline(tmp_path):
    assert main(["evaluate", "--results", str(RESULTS_DIR), "--min-lift", "100"]) == 1
    passed = tmp_path / "passed"
    assert main(["evaluate", "--results", str(RESULTS_DIR), "--min-lift", "100",
                 "--passed-out", str(passed)]) == 0
    assert passed.read_text() == "false"


def test_publish_writes_the_run_and_latest(tmp_path):
    dest = tmp_path / "bucket"
    assert main(["publish", "--results", str(RESULTS_DIR), "--dest", str(dest), "--run-id", "r1"]) == 0
    assert (dest / "runs" / "r1" / "results.json").exists()
    assert (dest / "latest" / "report.md").exists()
    # A second run replaces latest/ and keeps the first run's copy.
    assert main(["publish", "--results", str(RESULTS_DIR), "--dest", str(dest), "--run-id", "r2"]) == 0
    assert (dest / "runs" / "r1").exists() and (dest / "runs" / "r2").exists()


def test_gs_urls_map_to_the_fuse_mount():
    from synth.__main__ import _gcs_path
    assert _gcs_path("gs://b/p/q") == Path("/gcs/b/p/q")
    assert _gcs_path("/tmp/x") == Path("/tmp/x")
