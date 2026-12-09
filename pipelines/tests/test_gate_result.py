"""Reading a finished run's gate verdict (recommender_pipeline.gate_result) and the
submit command's CI flags. No GCP: the PipelineJob is a stand-in with the attributes
the Vertex SDK's has (state, task_details with task_name, state and outputs)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import recommender_pipeline as rp  # noqa: E402

RESOURCE = "projects/1/locations/us-central1/pipelineJobs/yardbird-recommender-20261210"


def task(name, state="SUCCEEDED", verdict_uri=None):
    outputs = {"verdict": NS(artifacts=[NS(uri=verdict_uri)])} if verdict_uri else {}
    return NS(task_name=name, state=NS(name=state), outputs=outputs)


def job(state="PIPELINE_STATE_SUCCEEDED", tasks=()):
    return NS(resource_name=RESOURCE, state=NS(name=state), task_details=list(tasks))


def passing_run():
    return job(tasks=[task("simulate and train"), task("evaluate and gate", verdict_uri="gs://b/verdict"),
                      task("gate passed"), task("publish")])


def test_a_run_whose_publish_ran_passed_and_carries_its_checks():
    seen = []

    def read(uri):
        seen.append(uri)
        return {"passed": True, "checks": [{"name": "beats_population", "passed": True}]}

    result = rp.gate_result(passing_run(), read_json=read)
    assert result["passed"] is True and result["pipeline_state"] == "PIPELINE_STATE_SUCCEEDED"
    assert seen == ["gs://b/verdict"] and result["verdict"]["checks"][0]["name"] == "beats_population"
    assert result["console"].endswith("/pipelines/runs/yardbird-recommender-20261210?project=" + rp.PROJECT)


def test_a_failed_gate_skips_publish_and_is_not_a_pass():
    skipped = job(tasks=[task("simulate and train"), task("evaluate and gate", verdict_uri="gs://b/v"),
                         task("gate passed", state="SKIPPED")])
    assert rp.gate_result(skipped, read_json=lambda uri: {"passed": False})["passed"] is False
    publish_skipped = job(tasks=[task("evaluate and gate"), task("publish", state="SKIPPED")])
    assert rp.gate_result(publish_skipped, read_json=lambda uri: {})["passed"] is False


def test_a_failed_or_unfinished_run_is_not_a_pass_even_with_a_publish_task():
    for state in ("PIPELINE_STATE_FAILED", "PIPELINE_STATE_RUNNING", "PIPELINE_STATE_CANCELLED"):
        run = job(state=state, tasks=[task("evaluate and gate"), task("publish")])
        assert rp.gate_result(run, read_json=lambda uri: {})["passed"] is False, state


def test_the_verdict_is_a_report_never_the_decision():
    def unreadable(uri):
        raise PermissionError("no access")

    result = rp.gate_result(passing_run(), read_json=unreadable)
    assert result["passed"] is True and result["verdict"] is None


def test_submit_with_require_pass_exits_3_on_a_failed_gate(monkeypatch, tmp_path, capsys):
    failed = job(tasks=[task("evaluate and gate", verdict_uri="gs://b/v"), task("gate passed", state="SKIPPED")])
    calls = []
    monkeypatch.setattr(rp, "submit", lambda *a, **k: calls.append(a) or failed)
    monkeypatch.setattr(rp, "read_gcs_json", lambda uri: {"passed": False, "checks": []})
    out = tmp_path / "verdict.json"
    code = rp.main(["submit", "--bucket", "b", "--service-account", "sa", "--quick",
                    "--verdict-out", str(out), "--require-pass"])
    assert code == rp.GATE_FAILED_EXIT
    assert calls and calls[0][3] is True  # waited for the run
    written = json.loads(out.read_text())
    assert written["passed"] is False and written["verdict"] == {"passed": False, "checks": []}
    assert RESOURCE in capsys.readouterr().out


def test_submit_with_require_pass_exits_0_on_a_pass(monkeypatch):
    monkeypatch.setattr(rp, "submit", lambda *a, **k: passing_run())
    monkeypatch.setattr(rp, "read_gcs_json", lambda uri: {"passed": True})
    assert rp.main(["submit", "--bucket", "b", "--service-account", "sa", "--require-pass"]) == 0


def test_submit_without_ci_flags_does_not_wait(monkeypatch):
    calls = []
    monkeypatch.setattr(rp, "submit", lambda *a, **k: calls.append(a) or passing_run())
    assert rp.main(["submit", "--bucket", "b", "--service-account", "sa"]) == 0
    assert calls[0][3] is False
