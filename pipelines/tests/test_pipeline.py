"""The pipeline compiles to the graph the README describes. No GCP access: compiling
is local, and submit is not called."""
import sys
from pathlib import Path

import pytest
import yaml  # PyYAML comes with kfp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import recommender_pipeline as rp  # noqa: E402


@pytest.fixture(scope="module")
def spec(tmp_path_factory):
    path = rp.compile_to(tmp_path_factory.mktemp("spec") / "pipeline.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_three_steps_publish_behind_the_gate(spec):
    tasks = spec["root"]["dag"]["tasks"]
    assert {"simulate", "evaluate"} <= set(tasks)
    condition = next(t for name, t in tasks.items() if name.startswith("condition"))
    assert "evaluate-passed" in condition["triggerPolicy"]["condition"]
    assert "== 'true'" in condition["triggerPolicy"]["condition"]
    inner = spec["components"][condition["componentRef"]["name"]]["dag"]["tasks"]
    assert set(inner) == {"publish"}


def test_every_step_runs_the_synth_cli_in_one_image(spec):
    executors = spec["deploymentSpec"]["executors"]
    assert set(executors) == {"exec-simulate", "exec-evaluate", "exec-publish"}
    for name, ex in executors.items():
        container = ex["container"]
        assert container["image"] == rp.IMAGE
        assert container["command"][:3] == ["python", "-m", "synth"]
        assert container["command"][3] == name.removeprefix("exec-")


def test_simulate_logs_nothing_and_evaluate_reads_the_secret(spec):
    executors = spec["deploymentSpec"]["executors"]
    sim_env = {e["name"]: e["value"] for e in executors["exec-simulate"]["container"]["env"]}
    assert sim_env == {"WANDB_MODE": "disabled"}
    ev_env = {e["name"]: e["value"] for e in executors["exec-evaluate"]["container"]["env"]}
    assert ev_env["WANDB_API_KEY_SECRET"].startswith("projects/")
    assert "WANDB_API_KEY" not in ev_env  # the key itself never enters the spec
    assert executors["exec-simulate"]["container"]["resources"]["resourceCpuLimit"] == str(rp.SIMULATE_CPUS)


def test_defaults_are_the_committed_report_size(spec):
    params = spec["root"]["inputDefinitions"]["parameters"]
    defaults = {k: v.get("defaultValue") for k, v in params.items()}
    assert defaults["users"] == 200 and defaults["events"] == 600 and defaults["days"] == 30
    assert defaults["seed"] == 7 and defaults["seeds"] == 8
    assert "dest" in params and params["dest"].get("defaultValue") is None
