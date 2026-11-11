"""The extractor pipeline's own steps (pipelines/extractor_pipeline.py), as commands.

    extract   python main.py --dry-run --report-dir R            (main.py)
    gate      python steps.py gate --report R --passed-out P --verdict-out V
    post      python main.py --post-file R/events.json           (main.py; only if the gate passed)
    publish   python steps.py publish --report R --dest gs://B/extractor --run-id J

The gate decides whether a run looks healthy enough to post. A run that posts
nothing is cheap; a run that posts a model's bad night into the app is not. Posting
only upserts, so a run blocked by the gate leaves yesterday's events in place.

It fails the run when any of these hold:
    - fewer than --min-accepted events were accepted in total
    - more than --max-failed-share of the targets failed outright
    - more than --max-rejected-share of all candidates were rejected (the model,
      or a site, misbehaving across the board)
    - a record in events.json does not validate against event.schema.json (the
      backend would refuse its whole batch)
    - with --block-on-anomalies, any target history.py flagged as broken
Otherwise it passes; anomalies are listed in the verdict either way.

publish copies the report folder to <dest>/runs/<run-id>/ and <dest>/latest/. A
gs:// destination is written through the Cloud Storage FUSE mount that Vertex AI
gives every step (/gcs/<bucket>/...); a local path is written directly, which is
what a local run uses.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

import config


def gate(report: Path, *, min_accepted: int, max_failed_share: float, max_rejected_share: float,
         block_on_anomalies: bool, event_schema: dict) -> dict:
    summary = json.loads((report / "summary.json").read_text(encoding="utf-8"))
    events = json.loads((report / "events.json").read_text(encoding="utf-8"))
    targets = summary.get("targets", [])
    ran = [t for t in targets if t.get("status") != "skipped"]
    failed = [t["source_id"] for t in ran if t.get("status") == "failed"]
    accepted = sum(t.get("accepted", 0) for t in targets)
    rejected = sum(t.get("rejected", 0) for t in targets)
    validator = Draft202012Validator(event_schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    invalid = [f"{e.get('source_id')}/{e.get('external_id')}: {err.message}"
               for e in events for err in validator.iter_errors(e)][:10]
    anomalies = summary.get("anomalies", [])

    reasons = []
    if len(events) < min_accepted:
        reasons.append(f"{len(events)} events accepted, fewer than the minimum {min_accepted}")
    failed_share = len(failed) / len(ran) if ran else 1.0
    if failed_share > max_failed_share:
        reasons.append(f"{len(failed)} of {len(ran)} targets failed ({', '.join(failed)}), "
                       f"more than {max_failed_share:.0%}")
    rejected_share = rejected / (accepted + rejected) if accepted + rejected else 0.0
    if rejected_share > max_rejected_share:
        reasons.append(f"{rejected_share:.0%} of candidates were rejected, more than {max_rejected_share:.0%}")
    if invalid:
        reasons.append(f"{len(invalid)} record(s) fail event.schema.json, e.g. {invalid[0]}")
    if block_on_anomalies and anomalies:
        reasons.append(f"{len(anomalies)} source(s) look broken: "
                       + "; ".join(a.get("source_id", "?") for a in anomalies))
    return {
        "passed": not reasons,
        "reasons": reasons,
        "run_id": summary.get("run_id"),
        "provenance": summary.get("provenance"),
        "events": len(events),
        "targets": len(targets),
        "targets_failed": failed,
        "targets_skipped": [t["source_id"] for t in targets if t.get("status") == "skipped"],
        "rejected_share": round(rejected_share, 3),
        "anomalies": anomalies,
        "thresholds": {"min_accepted": min_accepted, "max_failed_share": max_failed_share,
                       "max_rejected_share": max_rejected_share, "block_on_anomalies": block_on_anomalies},
    }


def local_path(dest: str) -> Path:
    """gs://bucket/path -> /gcs/bucket/path, Vertex AI's Cloud Storage FUSE mount."""
    return Path("/gcs/" + dest[len("gs://"):]) if dest.startswith("gs://") else Path(dest)


def publish(report: Path, dest: str, run_id: str) -> list[Path]:
    root = local_path(dest)
    out = []
    for target in (root / "runs" / run_id, root / "latest"):
        if target.exists() and target.name == "latest":
            shutil.rmtree(target)
        shutil.copytree(report, target, dirs_exist_ok=True)
        out.append(target)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("gate", help="decide whether a run's events may be posted")
    g.add_argument("--report", required=True, help="the run folder (main.py --report-dir)")
    g.add_argument("--passed-out", required=True, help="file to write 'true' or 'false' to")
    g.add_argument("--verdict-out", required=True, help="file to write the verdict JSON to")
    g.add_argument("--min-accepted", type=int, default=20)
    g.add_argument("--max-failed-share", type=float, default=0.34)
    g.add_argument("--max-rejected-share", type=float, default=0.6)
    g.add_argument("--block-on-anomalies", action="store_true")
    p = sub.add_parser("publish", help="copy a run folder to <dest>/runs/<run-id>/ and <dest>/latest/")
    p.add_argument("--report", required=True)
    p.add_argument("--dest", required=True, help="gs://bucket/prefix (through /gcs/) or a local folder")
    p.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)

    if args.command == "gate":
        schema = json.loads(config.EVENT_SCHEMA_FILE.read_text(encoding="utf-8"))
        verdict = gate(Path(args.report), min_accepted=args.min_accepted,
                       max_failed_share=args.max_failed_share, max_rejected_share=args.max_rejected_share,
                       block_on_anomalies=args.block_on_anomalies, event_schema=schema)
        for path, text in ((args.passed_out, "true" if verdict["passed"] else "false"),
                           (args.verdict_out, json.dumps(verdict, indent=2))):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text, encoding="utf-8")
        print(json.dumps(verdict, indent=2))
        return 0   # a failed gate is a verdict, not a crash: the pipeline branches on it
    for target in publish(Path(args.report), args.dest, args.run_id):
        print(f"published {args.report} -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
