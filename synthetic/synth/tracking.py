"""Experiment tracking: send one simulation's settings, curves and fit to Weights & Biases.

Off unless a key is present, so CI, laptops and teammates without an account run
exactly as before. The key comes from WANDB_API_KEY, or, inside a Vertex AI
pipeline, from Secret Manager: WANDB_API_KEY_SECRET names the secret version
(projects/<p>/secrets/<name>/versions/latest) and the step's service account
reads it through the metadata server, so the key never sits in a pipeline
parameter or an image. `wandb` itself is an optional extra (`uv sync --extra
tracking`); without it a key only earns a warning, never a failed run.

What one run logs:

    config    size, campuses, priors, vary weight, git commit, where it ran
    history   per simulated day: top-10 hit rate and engagement for every ranking
              method, and the shifted users' hit rate in the interest-shift scenario
    summary   the headline per method, lift over the crowd feed, the engagement
              fit (n, AUC against the priors' AUC, weights), adaptation days, the
              rebuild invariant, and whatever the caller adds (the pipeline's gate)
    files     results.json, report.md and the charts, as one versioned artifact

    log_run(results, out_dir, extra_summary=None, job_type="simulate") -> run URL or None
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

PROJECT_DEFAULT = "yardbird"
METADATA_TOKEN_URL = ("http://metadata.google.internal/computeMetadata/v1/"
                      "instance/service-accounts/default/token")


def api_key() -> str | None:
    """The W&B key from the environment, else from Secret Manager, else None."""
    key = os.environ.get("WANDB_API_KEY", "").strip()
    if key:
        return key
    secret = os.environ.get("WANDB_API_KEY_SECRET", "").strip()
    return _read_secret(secret) if secret else None


def _read_secret(version: str) -> str | None:
    """Secret Manager over REST with the metadata server's token: stdlib only, so the
    image needs no Google client library. None (with a warning) on any failure."""
    import base64
    try:
        req = urllib.request.Request(METADATA_TOKEN_URL, headers={"Metadata-Flavor": "Google"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            token = json.load(resp)["access_token"]
        req = urllib.request.Request(f"https://secretmanager.googleapis.com/v1/{version}:access",
                                     headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.load(resp)["payload"]["data"]
        return base64.b64decode(payload).decode("utf-8").strip() or None
    except Exception as exc:  # noqa: BLE001 - tracking must never fail the run
        print(f"tracking: could not read {version} ({exc}); not logging to W&B", file=sys.stderr)
        return None


def git_commit() -> str:
    """GIT_COMMIT when an image baked it in, else the checkout's short hash, else unknown."""
    commit = os.environ.get("GIT_COMMIT", "").strip()
    if commit and commit != "unknown":
        return commit
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True, cwd=Path(__file__).resolve().parent).stdout.strip()
    except Exception:  # noqa: BLE001 - no git in the image, or not a checkout
        return "unknown"


def summarize(results: dict) -> dict:
    """The flat numbers a run is compared by. Pure, so the pipeline's gate reads the same ones."""
    learning = results["learning"]
    head = learning.get("headline") or {}
    out: dict = {}
    for policy, numbers in head.items():
        for name, value in numbers.items():
            out[f"headline/{policy}/{name}"] = value
    personalized = (head.get("personalized") or {}).get("hit10")
    population = (head.get("population") or {}).get("hit10")
    if personalized is not None and population:
        out["lift/over_population"] = round(personalized / population - 1.0, 4)
    chronological = (head.get("chronological") or {}).get("hit10")
    if personalized is not None and chronological:
        out["lift/over_chronological"] = round(personalized / chronological - 1.0, 4)
    fit = learning.get("fit") or {}
    info = fit.get("info") or {}
    for name in ("n", "positives", "auc", "prior_auc", "day"):
        if info.get(name) is not None:
            out[f"fit/{name}"] = info[name]
    for name, value in (fit.get("weights") or {}).items():
        out[f"fit/weight/{name}"] = value
    adaptation = (results.get("shift") or {}).get("adaptation") or {}
    for name in ("back_ahead", "recovered"):
        if adaptation.get(name) is not None:
            out[f"adaptation/{name}"] = adaptation[name]
    if learning.get("rebuild_max_difference") is not None:
        out["invariant/rebuild_max_difference"] = learning["rebuild_max_difference"]
    return out


def _config(results: dict) -> dict:
    cfg = dict(results["learning"].get("config") or {})
    cfg["git_commit"] = git_commit()
    cfg["where"] = "vertex" if os.environ.get("AIP_JOB_NAME") or os.environ.get("CLOUD_ML_JOB_ID") else "local"
    return cfg


def _history(results: dict) -> list[dict]:
    """One row per simulated day, every ranking method side by side."""
    learning = results["learning"]
    shift = (results.get("shift") or {}).get("adaptation") or {}
    days = learning["config"]["days"]
    rows = []
    for d in range(days):
        row: dict = {"day": d + 1}
        for policy, m in learning["policies"].items():
            for series in ("hit10", "engagement"):
                values = m.get(series) or []
                if d < len(values) and values[d] is not None:
                    row[f"{series}/{policy}"] = values[d]
        for policy, values in (shift.get("hit10") or {}).items():
            if d < len(values) and values[d] is not None:
                row[f"shift_hit10/{policy}"] = values[d]
        rows.append(row)
    return rows


def log_run(results: dict, out_dir: str | Path, extra_summary: dict | None = None,
            job_type: str = "simulate") -> str | None:
    """Log one finished simulation to W&B; returns the run's URL, or None when tracking is off."""
    if os.environ.get("WANDB_MODE", "").lower() == "disabled":
        return None
    key = api_key()
    if not key:
        return None
    try:
        import wandb
    except ImportError:
        print("tracking: a W&B key is set but wandb is not installed (uv sync --extra tracking); "
              "not logging", file=sys.stderr)
        return None

    os.environ["WANDB_API_KEY"] = key
    run = wandb.init(project=os.environ.get("WANDB_PROJECT") or PROJECT_DEFAULT,
                     entity=os.environ.get("WANDB_ENTITY") or None,
                     job_type=job_type, config=_config(results))
    try:
        run.define_metric("day")
        run.define_metric("*", step_metric="day")
        for row in _history(results):
            run.log(row)
        summary = summarize(results)
        summary.update(extra_summary or {})
        run.summary.update(summary)

        out = Path(out_dir)
        artifact = wandb.Artifact(name="synthetic-results", type="simulation-results",
                                  metadata={"git_commit": _config(results)["git_commit"]})
        for name in ("results.json", "report.md", "learning_curve.svg", "robustness.svg",
                     "adaptation.svg", "subgroups.svg"):
            if (out / name).exists():
                artifact.add_file(str(out / name))
        run.log_artifact(artifact)
        charts = {f"charts/{name}": wandb.Html((out / f"{name}.svg").read_text(encoding="utf-8"))
                  for name in ("learning_curve", "adaptation", "robustness") if (out / f"{name}.svg").exists()}
        if charts:
            run.log({"day": results["learning"]["config"]["days"], **charts})
        return run.url
    finally:
        run.finish()
