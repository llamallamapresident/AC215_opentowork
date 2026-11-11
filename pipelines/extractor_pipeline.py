"""The extractor's run, on Vertex AI Pipelines: extract, gate, then post and publish.

    extract  ->  gate  ->  [gate passed]  ->  post (if a backend URL is given)
                                         ->  publish

extract   every target in contracts/fixtures/targets.json, read as a normal run
          does, but not posted (`python main.py --dry-run --report-dir ...`).
          Output: the run folder: events.json, summary.json, accepted.jsonl,
          rejected.jsonl, failed.json.
gate      `python steps.py gate`: enough events accepted, few targets failed, not
          most candidates rejected, every record valid against event.schema.json;
          optionally, no source flagged as broken by its history. Output:
          passed (true/false) and the verdict JSON.
post      only when the gate passed and backend_url is set: `python main.py
          --post-file events.json` to the backend's ingest endpoint.
publish   only when the gate passed: the run folder to gs://<bucket>/extractor/
          runs/<pipeline job>/ and .../latest/.

Every step is a container step in the extractor image (extractor/Dockerfile),
running the same commands a laptop does. CACHE_DIR is on the bucket, through the
Cloud Storage FUSE mount Vertex gives every step (/gcs/<bucket>/...), so page
snapshots, cached model answers, places and each source's run history persist
between runs: an unchanged page is never sent to the model twice, and history.py
can flag a source that broke since the last run.

The model is reached through llm-service (llm_base_url). Without one, the run is
--structured-only: the targets read through the model are skipped (shown as such
in the verdict), and the platform API, feed and markup sources still run.

    uv run python extractor_pipeline.py compile [--out build/extractor_pipeline.yaml]
    uv run python extractor_pipeline.py submit --bucket B --service-account SA \\
        [--llm-base-url URL] [--backend-url URL] [--wait]
    uv run python extractor_pipeline.py local [--out DIR] [--only a,b] [--backend-url URL]

`local` runs the same three commands, in order and with the same branch on the
gate, in a local checkout of extractor/ (no Docker, no GCP): how to try a change
before building the image. See EXTRACTOR.md in this folder.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from kfp import compiler, dsl  # no `from __future__ import annotations`: kfp reads the real types

PROJECT = os.environ.get("GCP_PROJECT", "yardbird-ac215")
REGION = os.environ.get("GCP_REGION", "us-central1")
IMAGE = os.environ.get("EXTRACTOR_IMAGE", f"{REGION}-docker.pkg.dev/{PROJECT}/yardbird/extractor:latest")
NAME = "yardbird-extractor"
HERE = Path(__file__).resolve().parent
EXTRACTOR = HERE.parent / "extractor"


# The two steps that need an environment variable from a pipeline parameter run one
# fixed shell line, with the values as its positional arguments ($1, $2, ...).
EXTRACT_SH = ('export CACHE_DIR="$1"; [ -n "$2" ] && export LLM_BASE_URL="$2"; '
              'exec python main.py --dry-run --report-dir "$3" $([ -z "$2" ] && echo --structured-only)')
POST_SH = 'export BACKEND_URL="$1"; exec python main.py --post-file "$2/events.json"'


@dsl.container_component
def extract(cache_dir: str, llm_base_url: str, report: dsl.Output[dsl.Artifact]):
    # No llm_base_url: --structured-only, so the model's targets are skipped rather than failed.
    return dsl.ContainerSpec(image=IMAGE, command=["sh", "-c", EXTRACT_SH],
                             args=["extract", cache_dir, llm_base_url, report.path])


@dsl.container_component
def gate(report: dsl.Input[dsl.Artifact], min_accepted: int, max_failed_share: float,
         max_rejected_share: float, passed: dsl.OutputPath(str), verdict: dsl.Output[dsl.Artifact]):
    return dsl.ContainerSpec(
        image=IMAGE,
        command=["python", "steps.py", "gate"],
        args=["--report", report.path, "--min-accepted", min_accepted,
              "--max-failed-share", max_failed_share, "--max-rejected-share", max_rejected_share,
              "--passed-out", passed, "--verdict-out", verdict.path])


@dsl.container_component
def post(report: dsl.Input[dsl.Artifact], backend_url: str):
    return dsl.ContainerSpec(image=IMAGE, command=["sh", "-c", POST_SH],
                             args=["post", backend_url, report.path])


@dsl.container_component
def publish(report: dsl.Input[dsl.Artifact], dest: str, run_id: str):
    return dsl.ContainerSpec(
        image=IMAGE,
        command=["python", "steps.py", "publish"],
        args=["--report", report.path, "--dest", dest, "--run-id", run_id])


@dsl.pipeline(name=NAME, description="Extract every target, gate the run, then post and publish.")
def extractor_pipeline(dest: str, cache_dir: str, llm_base_url: str = "", backend_url: str = "",
                       min_accepted: int = 20, max_failed_share: float = 0.34,
                       max_rejected_share: float = 0.6):
    ex = extract(cache_dir=cache_dir, llm_base_url=llm_base_url)
    ex.set_display_name("extract")
    ex.set_cpu_limit("2").set_memory_limit("4G")

    gt = gate(report=ex.outputs["report"], min_accepted=min_accepted, max_failed_share=max_failed_share,
              max_rejected_share=max_rejected_share)
    gt.set_display_name("gate")

    with dsl.If(gt.outputs["passed"] == "true", name="gate passed"):
        pub = publish(report=ex.outputs["report"], dest=dest, run_id=dsl.PIPELINE_JOB_NAME_PLACEHOLDER)
        pub.set_display_name("publish")
        with dsl.If(backend_url != "", name="backend given"):
            ps = post(report=ex.outputs["report"], backend_url=backend_url)
            ps.set_display_name("post to backend")


def compile_to(path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    compiler.Compiler().compile(extractor_pipeline, package_path=str(path))
    return path


def submit(bucket: str, service_account: str, llm_base_url: str, backend_url: str, wait: bool,
           template: Path) -> str:
    from google.cloud import aiplatform  # only the submit path needs the SDK

    aiplatform.init(project=PROJECT, location=REGION, staging_bucket=f"gs://{bucket}")
    job = aiplatform.PipelineJob(
        display_name=NAME,
        template_path=str(template),
        pipeline_root=f"gs://{bucket}/pipeline-root",
        parameter_values={"dest": f"gs://{bucket}/extractor", "cache_dir": f"/gcs/{bucket}/extractor-cache",
                          "llm_base_url": llm_base_url, "backend_url": backend_url},
        enable_caching=False,   # every run reads the sites again; the extractor's own cache saves the cost
    )
    job.submit(service_account=service_account)
    if wait:
        job.wait()
    return job.resource_name


def local(out: Path, only: str, backend_url: str, llm_base_url: str) -> int:
    """The same three steps, in order, with the same branch, in a local extractor/ checkout."""
    run_id = "local-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report, verdict, passed = out / run_id / "report", out / run_id / "verdict.json", out / run_id / "passed"
    env = dict(os.environ)
    if llm_base_url:
        env["LLM_BASE_URL"] = llm_base_url
    # The extractor's own environment, not this one: EXTRACTOR_PYTHON, else `uv run` in extractor/
    # (without this project's UV_PROJECT_ENVIRONMENT, so uv picks the extractor's).
    python = [os.environ["EXTRACTOR_PYTHON"]] if os.environ.get("EXTRACTOR_PYTHON") else ["uv", "run", "python"]
    if not os.environ.get("EXTRACTOR_PYTHON"):
        env.pop("UV_PROJECT_ENVIRONMENT", None)

    def step(name, args, extra_env=None):
        print(f"\n== {name}: python {' '.join(args)}", flush=True)
        return subprocess.run([*python, *args], cwd=EXTRACTOR, env={**env, **(extra_env or {})}).returncode

    extract_args = ["main.py", "--dry-run", "--report-dir", str(report)]
    if only:
        extract_args += ["--only", only]
    if not llm_base_url and not os.environ.get("LLM_BASE_URL"):
        extract_args.append("--structured-only")
    if step("extract", extract_args) != 0:
        print("extract failed: nothing to gate")
        return 1
    step("gate", ["steps.py", "gate", "--report", str(report), "--passed-out", str(passed),
                  "--verdict-out", str(verdict)])
    if passed.read_text(encoding="utf-8").strip() != "true":
        print(f"\ngate failed: nothing posted or published. Verdict: {verdict}")
        print("\n".join("  - " + r for r in json.loads(verdict.read_text(encoding="utf-8"))["reasons"]))
        return 0
    step("publish", ["steps.py", "publish", "--report", str(report), "--dest", str(out / "published"),
                     "--run-id", run_id])
    if backend_url:
        step("post to backend", ["main.py", "--post-file", str(report / "events.json")],
             {"BACKEND_URL": backend_url})
    print(f"\ngate passed. Published under {out / 'published'}; verdict: {verdict}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    comp = sub.add_parser("compile", help="write the pipeline spec (YAML)")
    comp.add_argument("--out", default=str(HERE / "build" / "extractor_pipeline.yaml"))
    sb = sub.add_parser("submit", help="compile, then start one run on Vertex AI")
    sb.add_argument("--bucket", required=True, help="GCS bucket: pipeline root, cache and published runs")
    sb.add_argument("--service-account", required=True, help="the identity the steps run as")
    sb.add_argument("--llm-base-url", default="", help="llm-service as the steps can reach it, with /v1")
    sb.add_argument("--backend-url", default="", help="the backend to post to; empty: publish only")
    sb.add_argument("--wait", action="store_true", help="block until the run finishes")
    lo = sub.add_parser("local", help="run the same steps here, without Docker or GCP")
    lo.add_argument("--out", default=str(HERE / "build" / "local"))
    lo.add_argument("--only", default="", help="comma-separated source_ids (default: every target)")
    lo.add_argument("--backend-url", default="", help="post here when the gate passes; empty: do not post")
    lo.add_argument("--llm-base-url", default="", help="llm-service; empty: LLM_BASE_URL, else structured only")
    args = parser.parse_args(argv)

    if args.command == "compile":
        print(compile_to(args.out))
        return 0
    if args.command == "local":
        return local(Path(args.out), args.only, args.backend_url, args.llm_base_url)
    template = compile_to(HERE / "build" / f"{NAME}.yaml")
    print(submit(args.bucket, args.service_account, args.llm_base_url, args.backend_url, args.wait, template))
    return 0


if __name__ == "__main__":
    sys.exit(main())
