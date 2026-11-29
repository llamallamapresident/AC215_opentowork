"""The recommender's training and evaluation workflow, on Vertex AI Pipelines.

    simulate  ->  evaluate  ->  [gate passed]  ->  publish

simulate   synthetic users with known tastes browse for 30 days while the real
           recommender code ranks their feeds and refits the engagement model
           nightly, as the backend's `app.ranking --offline` does in production
           (synthetic/). Output: results.json, report.md and the charts.
evaluate   the gate (synthetic/synth/evaluate.py): personalization beats the crowd
           and chronological feeds, the refit is no worse than the priors, the
           totals rebuild exactly. Logs the run, the curves and the verdict to W&B.
publish    only when the gate passed: the results go to gs://<bucket>/synthetic/
           runs/<pipeline job>/ and gs://<bucket>/synthetic/latest/.

Every step is a container step in the synthetic image (synthetic/Dockerfile),
running the same `python -m synth` commands as a laptop does. The workflow is
offline: it reads and writes nothing the app uses, and the app's nightly refit
on real signals is unchanged.

    uv run python recommender_pipeline.py compile [--out recommender_pipeline.yaml]
    uv run python recommender_pipeline.py submit --bucket B --service-account SA [--quick] [--wait]

See README.md in this folder for the one-time setup (bucket, service account,
secret) and what each run leaves behind.
"""
import argparse
import os
import sys
from pathlib import Path

from kfp import compiler, dsl  # no `from __future__ import annotations`: kfp reads the real types

PROJECT = os.environ.get("GCP_PROJECT", "yardbird-ac215")
REGION = os.environ.get("GCP_REGION", "us-central1")
IMAGE = os.environ.get(
    "SYNTH_IMAGE", f"{REGION}-docker.pkg.dev/{PROJECT}/yardbird/synthetic:latest")
# The W&B key is read at run time from Secret Manager by the evaluate step
# (synth/tracking.py); the pipeline only carries the secret's name.
WANDB_SECRET = os.environ.get(
    "WANDB_API_KEY_SECRET", f"projects/{PROJECT}/secrets/wandb-api-key/versions/latest")
WANDB_ENTITY = os.environ.get("WANDB_ENTITY", "dwang22-harvard-university")
WANDB_PROJECT = os.environ.get("WANDB_PROJECT", "yardbird")
NAME = "yardbird-recommender"
SIMULATE_CPUS = 8


@dsl.container_component
def simulate(users: int, events: int, days: int, seed: int, seeds: int, results: dsl.Output[dsl.Artifact]):
    return dsl.ContainerSpec(
        image=IMAGE,
        command=["python", "-m", "synth", "simulate"],
        args=["--users", users, "--events", events, "--days", days, "--seed", seed,
              "--seeds", seeds, "--workers", str(SIMULATE_CPUS), "--out", results.path])


@dsl.container_component
def evaluate(results: dsl.Input[dsl.Artifact], min_lift: float, passed: dsl.OutputPath(str),
             verdict: dsl.Output[dsl.Artifact]):
    return dsl.ContainerSpec(
        image=IMAGE,
        command=["python", "-m", "synth", "evaluate"],
        args=["--results", results.path, "--min-lift", min_lift,
              "--passed-out", passed, "--gate-out", verdict.path])


@dsl.container_component
def publish(results: dsl.Input[dsl.Artifact], dest: str, run_id: str):
    return dsl.ContainerSpec(
        image=IMAGE,
        command=["python", "-m", "synth", "publish"],
        args=["--results", results.path, "--dest", dest, "--run-id", run_id])


@dsl.pipeline(name=NAME, description="Simulate users, refit the engagement model, gate, publish.")
def recommender_pipeline(dest: str, users: int = 200, events: int = 600, days: int = 30,
                         seed: int = 7, seeds: int = 8, min_lift: float = 0.10):
    sim = simulate(users=users, events=events, days=days, seed=seed, seeds=seeds)
    sim.set_display_name("simulate and train")
    sim.set_cpu_limit(str(SIMULATE_CPUS)).set_memory_limit("16G")
    # One W&B run per pipeline run, from the evaluate step with the verdict in it.
    sim.set_env_variable("WANDB_MODE", "disabled")

    ev = evaluate(results=sim.outputs["results"], min_lift=min_lift)
    ev.set_display_name("evaluate and gate")
    ev.set_env_variable("WANDB_API_KEY_SECRET", WANDB_SECRET)
    ev.set_env_variable("WANDB_ENTITY", WANDB_ENTITY)
    ev.set_env_variable("WANDB_PROJECT", WANDB_PROJECT)

    with dsl.If(ev.outputs["passed"] == "true", name="gate passed"):
        pub = publish(results=sim.outputs["results"], dest=dest, run_id=dsl.PIPELINE_JOB_NAME_PLACEHOLDER)
        pub.set_display_name("publish")


def compile_to(path) -> Path:
    path = Path(path)
    compiler.Compiler().compile(recommender_pipeline, package_path=str(path))
    return path


def submit(bucket: str, service_account: str, quick: bool, wait: bool, template: Path) -> str:
    from google.cloud import aiplatform  # only the submit path needs the SDK

    aiplatform.init(project=PROJECT, location=REGION, staging_bucket=f"gs://{bucket}")
    params = {"dest": f"gs://{bucket}/synthetic"}
    if quick:
        params.update(users=24, events=160, days=10, seeds=2)
    job = aiplatform.PipelineJob(
        display_name=NAME + ("-quick" if quick else ""),
        template_path=str(template),
        pipeline_root=f"gs://{bucket}/pipeline-root",
        parameter_values=params,
        enable_caching=False,
    )
    job.submit(service_account=service_account)
    if wait:
        job.wait()
    return job.resource_name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    comp = sub.add_parser("compile", help="write the pipeline spec (YAML)")
    comp.add_argument("--out", default="recommender_pipeline.yaml")
    sb = sub.add_parser("submit", help="compile, then start one run on Vertex AI")
    sb.add_argument("--bucket", required=True, help="GCS bucket for the pipeline root and the published results")
    sb.add_argument("--service-account", required=True, help="the identity the steps run as")
    sb.add_argument("--quick", action="store_true", help="the CI-sized simulation: 24 users, 10 days, 2 campuses")
    sb.add_argument("--wait", action="store_true", help="block until the run finishes")
    args = parser.parse_args(argv)

    if args.command == "compile":
        print(compile_to(args.out))
        return 0
    template = compile_to(Path(os.environ.get("TMPDIR", "/tmp")) / f"{NAME}.yaml")
    print(submit(args.bucket, args.service_account, args.quick, args.wait, template))
    return 0


if __name__ == "__main__":
    sys.exit(main())
