"""The extractor pipeline compiles to the graph EXTRACTOR.md describes. No GCP access:
compiling is local, and submit is not called."""
import sys
from pathlib import Path

import pytest
import yaml  # PyYAML comes with kfp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extractor_pipeline as xp  # noqa: E402


@pytest.fixture(scope="module")
def spec(tmp_path_factory):
    path = xp.compile_to(tmp_path_factory.mktemp("spec") / "extractor.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _conditions(dag: dict) -> list[tuple[str, dict]]:
    return [(name, t) for name, t in dag["tasks"].items() if name.startswith("condition")]


def test_publish_and_post_wait_for_the_gate(spec):
    tasks = spec["root"]["dag"]["tasks"]
    assert {"extract", "gate"} <= set(tasks)
    [(_, gate_passed)] = _conditions(spec["root"]["dag"])
    assert "gate-passed" in gate_passed["triggerPolicy"]["condition"]
    assert "== 'true'" in gate_passed["triggerPolicy"]["condition"]
    inner = spec["components"][gate_passed["componentRef"]["name"]]["dag"]
    assert "publish" in inner["tasks"]
    # Posting needs both the gate and a backend URL.
    [(_, backend_given)] = _conditions(inner)
    assert "backend_url" in backend_given["triggerPolicy"]["condition"]
    assert set(spec["components"][backend_given["componentRef"]["name"]]["dag"]["tasks"]) == {"post"}


def test_every_step_runs_the_extractor_cli_in_one_image(spec):
    executors = spec["deploymentSpec"]["executors"]
    assert set(executors) == {"exec-extract", "exec-gate", "exec-post", "exec-publish"}
    for ex in executors.values():
        assert ex["container"]["image"] == xp.IMAGE
    commands = {name: " ".join(ex["container"]["command"]) for name, ex in executors.items()}
    assert "python main.py --dry-run --report-dir" in commands["exec-extract"]
    assert "--structured-only" in commands["exec-extract"]           # when no gateway is given
    assert commands["exec-gate"] == "python steps.py gate"
    assert "python main.py --post-file" in commands["exec-post"]
    assert commands["exec-publish"] == "python steps.py publish"


def test_the_shell_steps_take_their_values_as_arguments(spec):
    # Values go in as $1, $2, ...: never pasted into the shell line itself.
    executors = spec["deploymentSpec"]["executors"]
    for name in ("exec-extract", "exec-post"):
        container = executors[name]["container"]
        assert container["command"][:2] == ["sh", "-c"]
        assert "{{$" not in container["command"][2]
        assert any("{{$" in a for a in container["args"])


def test_parameters_and_defaults(spec):
    params = spec["root"]["inputDefinitions"]["parameters"]
    defaults = {k: v.get("defaultValue") for k, v in params.items()}
    assert defaults["min_accepted"] == 20
    assert defaults["llm_base_url"] == "" and defaults["backend_url"] == ""
    assert "dest" in params and params["dest"].get("defaultValue") is None
    assert "cache_dir" in params and params["cache_dir"].get("defaultValue") is None
