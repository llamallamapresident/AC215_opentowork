"""Extractor: targets in, validated events out to the backend.

    python main.py                         every target in TARGETS_FILE
    python main.py --only harvard_seas     some targets, by source_id
    python main.py --targets failed.json   e.g. the failed list of an earlier run
    python main.py --dry-run               extract and report, post nothing
    python main.py --offline               replay cached snapshots, no network fetches
    python main.py --force                 call the LLM even for unchanged pages
    python main.py --fixtures              post contracts/fixtures/events.json (no scraping)
    python main.py --discover URL [--source-id ID]
                                           propose a target for a new site, for review
    python main.py --heal SOURCE_ID        propose a fix for a source that looks broken
    python main.py --discover-from FILE    --discover every target in FILE (crawler/out/candidates.json)

Reads targets in the contracts/target.schema.json format (what the crawler
emits), writes a report of every accepted and rejected record under
CACHE_DIR/runs/, and posts accepted events to BACKEND_URL. See README.md.

Every run also appends each target's numbers to CACHE_DIR/history/ and flags a
target whose numbers look wrong next to its own past runs (history.py). It
never changes a target: --discover and --heal write proposals to PENDING_DIR
(extractor/pending/) for a person to review (discover.py).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
import shutil

import httpx

import config
import discover
import history
import review
from cache import Cache
from fetch import Fetcher, FetchError
from geocode import Geocoder
from ingest import IngestError, post_events
from parsers import llm
from pipeline import Context, run_target
from report import RunReport, provenance
from targets import load_targets
from validate import Checker

log = logging.getLogger("extractor")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--targets", default=str(config.TARGETS_FILE), help="targets JSON file, or - for stdin")
    parser.add_argument("--only", default="", help="comma-separated source_ids to run")
    parser.add_argument("--dry-run", action="store_true", help="do not post to the backend")
    parser.add_argument("--report-dir", help="also copy the run report (events.json, summary.json, ...) here")
    parser.add_argument("--post-file", metavar="EVENTS_JSON",
                        help="post the events in a run's events.json and stop (the pipeline's post step)")
    parser.add_argument("--structured-only", action="store_true",
                        help="skip targets read through the model (parse: llm), e.g. with no gateway")
    parser.add_argument("--offline", action="store_true", help="use the latest cached snapshots instead of fetching")
    parser.add_argument("--force", action="store_true", help="call the LLM even if the page text is unchanged")
    parser.add_argument("--fixtures", action="store_true", help="post the fixture events instead of scraping")
    parser.add_argument("--no-geocode", action="store_true", help="do not add coordinates to places (geocode.py)")
    parser.add_argument("--discover", metavar="URL", help="propose a target for this site (written to PENDING_DIR)")
    parser.add_argument("--source-id", help="with --discover: the source_id to propose (default: from the host)")
    parser.add_argument("--heal", metavar="SOURCE_ID", help="propose a fix for this source (written to PENDING_DIR)")
    parser.add_argument("--discover-from", metavar="FILE",
                        help="--discover every target in FILE (the crawler's candidates.json)")
    parser.add_argument("--max-proposals", type=int, default=20,
                        help="with --discover-from: stop after this many proposals (default 20)")
    parser.add_argument("--no-trial", action="store_true",
                        help="with --discover/--heal: skip the trial extraction (no event preview)")
    parser.add_argument("--pending", action="store_true", help="list the proposals waiting in PENDING_DIR")
    parser.add_argument("--accept", metavar="SOURCE_ID",
                        help="move a proposal into targets.json and SOURCES.md (review.py)")
    parser.add_argument("--reject", metavar="SOURCE_ID",
                        help="delete a proposal and record why in REJECTED_FILE (needs --reason)")
    parser.add_argument("--reason", help="with --reject: why, so the site is not proposed again")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[extractor] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    http = httpx.Client(headers={"User-Agent": config.USER_AGENT})
    if args.fixtures:
        return post_fixtures(http)
    if args.post_file:
        return post_file(args.post_file, http)
    if args.discover or args.heal or args.discover_from:
        return propose(args, http)
    if args.pending or args.accept or args.reject:
        return review_cli(args)

    targets = load_targets(args.targets)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        targets = [t for t in targets if t.source_id in wanted]
    if args.structured_only:
        skipped = [t.source_id for t in targets if t.parse == "llm"]
        targets = [t for t in targets if t.parse != "llm"]
        if skipped:
            log.info("--structured-only: skipping %s (read through the model)", ", ".join(skipped))
    if not targets:
        log.error("no targets to run")
        return 1

    now = datetime.now(timezone.utc)
    event_schema = json.loads(config.EVENT_SCHEMA_FILE.read_text(encoding="utf-8"))
    cache = Cache(config.CACHE_DIR, keep=config.SNAPSHOTS_KEPT)
    report = RunReport(config.CACHE_DIR)
    report.provenance = provenance(args.targets, config.EVENT_SCHEMA_FILE)
    fetcher = Fetcher(cache, offline=args.offline)
    ctx = Context(
        fetcher=fetcher, http=http, cache=cache, checker=Checker(event_schema, now), report=report,
        event_schema=event_schema, now=now, extracted_at=now.isoformat(timespec="seconds"),
        dry_run=args.dry_run, force=args.force,
    )
    if args.structured_only:   # no model at all: event pages and venues fall back as in stub mode
        ctx._llm_mode, ctx._llm_mode_known = "stub", True
    # Coordinates for the map. Not offline: a replay must not hit the geocoders.
    if config.GEOCODE and not args.offline and not args.no_geocode:
        ctx.geocoder = Geocoder(config.CACHE_DIR, http, mode=ctx.llm_mode, now=now)
    log.info("%d target(s) from %s -> %s%s", len(targets), args.targets, config.BACKEND_URL,
             " (dry run)" if args.dry_run else "")
    try:
        for target in targets:
            run_target(target, ctx)
    finally:
        fetcher.close()
        http.close()

    if not args.offline:   # replayed pages say nothing new about a source
        anomalies = history.record_run(config.CACHE_DIR, report.run_id, report.results)
        report.anomalies = [a.to_json() for a in anomalies]
        for a in anomalies:
            log.warning("%s looks broken: %s. Propose a fix with: python main.py --heal %s",
                        a.source_id, a.summary(), a.source_id)

    out = report.write()
    if args.report_dir:   # the pipeline's artifact: a copy of the run folder where it wants it
        shutil.copytree(out, args.report_dir, dirs_exist_ok=True)
        log.info("report copied to %s", args.report_dir)
    print("\n" + report.table() + "\n")
    tokens = sum(r.prompt_tokens + r.completion_tokens for r in report.results)
    log.info("report: %s (LLM tokens this run: %d)", out, tokens)
    if report.failed_targets:
        log.info("%d target(s) failed; re-run them with: python main.py --targets %s",
                 len(report.failed_targets), out / "failed.json")

    # Non-zero only when nothing worked, so one flaky site does not fail a scheduled run.
    worked = any(r.status in ("ok", "dry-run", "skipped") for r in report.results)
    return 0 if worked else 1


def review_cli(args) -> int:
    """--pending / --accept / --reject: the person's side of the proposal gate (review.py)."""
    if sum(bool(x) for x in (args.pending, args.accept, args.reject)) > 1:
        log.error("use one of --pending, --accept, --reject")
        return 2
    try:
        if args.pending:
            print(review.listing())
        elif args.accept:
            print(review.accept(args.accept, targets_path=args.targets))
        else:
            print(review.reject(args.reject, args.reason or ""))
    except review.ReviewError as exc:
        log.error("%s", exc)
        return 1
    return 0


def propose(args, http: httpx.Client) -> int:
    """--discover / --discover-from / --heal: write proposals to PENDING_DIR; targets.json
    is never touched."""
    if sum(bool(x) for x in (args.discover, args.heal, args.discover_from)) > 1:
        log.error("use one of --discover, --discover-from, --heal")
        return 2
    now = datetime.now(timezone.utc)
    cache = Cache(config.CACHE_DIR, keep=config.SNAPSHOTS_KEPT)
    fetcher = Fetcher(cache, offline=args.offline)
    tools = discover.Tools(
        fetcher=fetcher, http=http, cache=cache, now=now,
        event_schema=json.loads(config.EVENT_SCHEMA_FILE.read_text(encoding="utf-8")),
        mode=llm.gateway_mode(http), run_trial=not args.no_trial,
    )
    try:
        if args.discover_from:
            return discover.discover_many(args.discover_from, tools, targets_path=args.targets,
                                          limit=args.max_proposals)
        if args.discover:
            jobs = [lambda: discover.discover(args.discover, tools, source_id=args.source_id,
                                              targets_path=args.targets)]
        else:
            inputs = discover.heal_inputs(args.heal, args.targets)
            if not inputs:
                log.error("no target with source_id %r in %s", args.heal, args.targets)
                return 1
            jobs = []
            for current, anomaly in inputs:
                log.info("%s: %s", args.heal, "history shows: " + "; ".join(anomaly["reasons"])
                         if anomaly else "history shows no anomaly; re-reading the site anyway")
                jobs.append(lambda current=current, anomaly=anomaly:
                            discover.heal(current, tools, anomaly=anomaly))
        status = 0
        for job in jobs:
            try:
                proposal = job()
            except FetchError as exc:
                log.error("could not read the site: %s", exc)
                status = 1
                continue
            if proposal["action"] == "fix" and not proposal["diff"]:
                print("\n" + discover.describe(proposal, None) + "\n")
                continue
            path = discover.write_pending(proposal)
            print("\n" + discover.describe(proposal, path) + "\n")
        return status
    finally:
        fetcher.close()
        http.close()


def post_fixtures(http: httpx.Client) -> int:
    """The old stub's behaviour, for frontend work with no network: post the 25 fixture events."""
    return post_file(config.CONTRACTS_DIR / "fixtures" / "events.json", http)


def post_file(path, http: httpx.Client) -> int:
    """Post events extracted earlier (a run's events.json): the pipeline's post step,
    after the gate (steps.py) passed the run that produced them."""
    events = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        totals = post_events(events, http)
    except IngestError as exc:
        log.error("%s", exc)
        return 1
    log.info("ingest response: 200 %s (%d events from %s)", json.dumps(totals, separators=(",", ":")),
             len(events), path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
