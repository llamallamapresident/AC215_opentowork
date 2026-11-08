"""CLI: `python -m synth simulate [--users N --events N --days D --seed S --seeds K --workers W --out DIR --quick]`
and `python -m synth report [--out DIR]`, which rewrites report.md and the charts
from the results.json already in --out, in a second, no simulation (for prose
and chart changes).

Two more commands are the Vertex AI pipeline's later steps (pipelines/), and run
the same way locally:

    python -m synth evaluate --results DIR [--min-lift 0.10]   the gate (synth/evaluate.py); exit 1 on a fail
    python -m synth publish --results DIR --dest gs://B/P       copy a passing run to P/runs/<id>/ and P/latest/

One command, three scenarios on the same campuses, three charts. Every scenario
runs on K campuses (seeds S, S+1, ...; default eight) in parallel, and each chart
line is their per-day mean with a band from the lowest campus to the highest
(synth/batch.py):

    learning    interest shift OFF      learning_curve.svg  does personalization learn?
    robustness  wrong seeded beliefs    robustness.svg      does it correct a wrong start?
    shift       interest shift ON       adaptation.svg      does it follow a changed taste?

Writes report.md, results.json and the SVGs to --out (default results/ next to
this package). --quick is the CI size: small enough to run in seconds, big
enough that the policies still separate.

With a W&B key set (WANDB_API_KEY, and `uv sync --extra tracking`), `simulate`
also logs the run to Weights & Biases (synth/tracking.py): `uv run --env-file
../.env python -m synth simulate` reads the key from the repo-root .env. No key,
no logging, nothing else changes.

On Windows the workers are spawned processes, so this module keeps its work
under the __main__ guard below and the worker function lives in synth/batch.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import shutil
from datetime import datetime, timezone

from . import batch, evaluate, report, simulate, tracking


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="synth", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sim = sub.add_parser("simulate", help="run the three-scenario simulation and write the report")
    sim.add_argument("--users", type=int, default=200)
    sim.add_argument("--events", type=int, default=600)
    sim.add_argument("--days", type=int, default=30)
    sim.add_argument("--seed", type=int, default=batch.FIRST_SEED, help="the first campus's seed; the rest follow it")
    sim.add_argument("--seeds", type=int, default=batch.SEEDS, help="how many campuses to average (default 8)")
    sim.add_argument("--workers", type=int, default=None, help="parallel processes (default: every core)")
    sim.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "results"))
    sim.add_argument("--quick", action="store_true",
                     help="the CI size: 24 users, 160 events, 10 days, 2 campuses")
    rep = sub.add_parser("report", help="rewrite report.md and the charts from --out/results.json, no simulation")
    rep.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "results"))
    ev = sub.add_parser("evaluate", help="check a finished run against the gate and log it to W&B")
    ev.add_argument("--results", required=True, help="the directory simulate wrote")
    ev.add_argument("--min-lift", type=float, default=evaluate.MIN_LIFT)
    ev.add_argument("--passed-out", help="write true/false here and exit 0 either way (the pipeline branches on it)")
    ev.add_argument("--gate-out", help="also write the verdict JSON here")
    pub = sub.add_parser("publish", help="copy a run's results to runs/<id>/ and latest/ under --dest")
    pub.add_argument("--results", required=True)
    pub.add_argument("--dest", required=True, help="gs://bucket/prefix (through /gcs on Vertex) or a local directory")
    pub.add_argument("--run-id", default=None, help="default: the UTC time")
    args = parser.parse_args(argv)

    if args.command == "evaluate":
        return _evaluate(args)
    if args.command == "publish":
        return _publish(args)

    if args.command == "report":
        saved = json.loads((Path(args.out) / "results.json").read_text(encoding="utf-8"))
        head = report.write(saved["learning"], saved["shift"], saved["robustness"],
                            saved["robustness_right_reference"], args.out)
        print(json.dumps({"out": str(args.out), "headline": head}, indent=2))
        return 0

    if args.quick:
        args.users, args.events, args.days, args.seeds = 24, 160, 10, 2
    size = dict(users_n=args.users, events_n=args.events, days=args.days)
    # Every scenario on every campus, in parallel, combined into a mean and a band.
    # The robustness scenario is four lines from two runs per campus: learning on
    # or off, crossed with a RIGHT or a WRONG seeded crowd table (the right one is
    # that campus's settled table from its learning run; the wrong one
    # WRONG_BELIEFS). Fixed rankings never learn; the other two are the system.
    runs = batch.run_all(size, seeds=args.seeds, first_seed=args.seed, workers=args.workers)
    learning, shifted = runs["learning"], runs["shift"]
    robust, robust_right = runs["robustness"], runs["robustness_right_reference"]
    head = report.write(learning, shifted, robust, robust_right, args.out)
    url = tracking.log_run({"learning": learning, "shift": shifted, "robustness": robust,
                            "robustness_right_reference": robust_right}, args.out)
    print(json.dumps({
        "out": str(args.out),
        "wandb": url,
        "campuses": learning["config"]["seeds"],
        "headline": head,
        "adaptation_days": {"back_ahead": shifted["adaptation"]["back_ahead"],
                            "recovered": shifted["adaptation"]["recovered"]},
        "wrong_beliefs_settle_at": report.final_third_mean(
            robust["policies"]["personalized"]["hit10"]),
        "static_wrong_settles_at": report.final_third_mean(
            robust["policies"]["static"]["hit10"]),
        "static_right_settles_at": report.final_third_mean(
            robust_right["policies"]["static"]["hit10"]),
    }, indent=2))
    return 0


def _evaluate(args) -> int:
    results_dir = Path(args.results)
    results = json.loads((results_dir / "results.json").read_text(encoding="utf-8"))
    verdict = evaluate.gate(results, min_lift=args.min_lift)
    url = tracking.log_run(results, results_dir, extra_summary=evaluate.gate_summary(verdict),
                           job_type="pipeline" if args.passed_out else "evaluate")
    outcome = {"passed": verdict["passed"], "checks": verdict["checks"], "wandb": url}
    print(json.dumps(outcome, indent=2, default=str))
    if args.gate_out:
        Path(args.gate_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.gate_out).write_text(json.dumps(outcome, indent=2, default=str), encoding="utf-8")
    if args.passed_out:
        Path(args.passed_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.passed_out).write_text("true" if verdict["passed"] else "false", encoding="utf-8")
        return 0
    return 0 if verdict["passed"] else 1


def _gcs_path(dest: str) -> Path:
    """gs://bucket/prefix as Vertex's Cloud Storage FUSE mount sees it (/gcs/bucket/prefix)."""
    if dest.startswith("gs://"):
        return Path("/gcs") / dest[len("gs://"):]
    return Path(dest)


def _publish(args) -> int:
    src = Path(args.results)
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = _gcs_path(args.dest)
    written = []
    for target in (dest / "runs" / run_id, dest / "latest"):
        if target.exists() and target.name == "latest":
            shutil.rmtree(target)
        shutil.copytree(src, target, dirs_exist_ok=True)
        written.append(str(target))
    print(json.dumps({"published": written}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
