"""Extractor: targets in, validated events out to the backend.

    python main.py                         every target in TARGETS_FILE
    python main.py --only harvard_seas     some targets, by source_id
    python main.py --targets failed.json   e.g. the failed list of an earlier run
    python main.py --dry-run               extract and report, post nothing
    python main.py --offline               replay cached snapshots, no network fetches
    python main.py --force                 call the LLM even for unchanged pages
    python main.py --fixtures              post contracts/fixtures/events.json (no scraping)

Reads targets in the contracts/target.schema.json format (what the crawler
emits), writes a report of every accepted and rejected record under
CACHE_DIR/runs/, and posts accepted events to BACKEND_URL. See README.md.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone

import httpx

import config
from cache import Cache
from fetch import Fetcher
from ingest import IngestError, post_events
from pipeline import Context, run_target
from report import RunReport, provenance
from targets import load_targets
from validate import Checker

# ----------------------------------------------------------------------------
# In plain words: the extractor's start button
#
# main.py reads the command-line flags, builds the shared tools for one run
# (the cache, the fetcher, the checker, the report), then hands every target to
# pipeline.run_target() one at a time. At the end it writes the run report and
# prints the per-source table.
#
#     targets.json --> [ pipeline.run_target(target) for each target ] --> report + table
#
# Reading order if you are new to this folder:
#     main.py -> pipeline.py -> fetch.py -> parsers/ -> details.py
#             -> normalize.py + tags.py -> validate.py -> dedupe.py -> ingest.py -> report.py
# ----------------------------------------------------------------------------
log = logging.getLogger("extractor")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--targets", default=str(config.TARGETS_FILE), help="targets JSON file, or - for stdin")
    parser.add_argument("--only", default="", help="comma-separated source_ids to run")
    parser.add_argument("--dry-run", action="store_true", help="do not post to the backend")
    parser.add_argument("--offline", action="store_true", help="use the latest cached snapshots instead of fetching")
    parser.add_argument("--force", action="store_true", help="call the LLM even if the page text is unchanged")
    parser.add_argument("--fixtures", action="store_true", help="post the fixture events instead of scraping")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[extractor] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    # One HTTP client for talking to OUR services (llm-service and the backend).
    # Web pages are fetched by a separate client inside Fetcher (fetch.py), which adds the
    # politeness rules (robots.txt, delays) that our own services do not need.
    http = httpx.Client(headers={"User-Agent": config.USER_AGENT})
    if args.fixtures:
        return post_fixtures(http)

    targets = load_targets(args.targets)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        targets = [t for t in targets if t.source_id in wanted]
    if not targets:
        log.error("no targets to run")
        return 1

    # One clock for the whole run. Every event posted in this run gets the same
    # `extracted_at`, which is also the name of the run's report folder, so any event in
    # the database can be traced back to the exact run (and page snapshot) it came from.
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
    log.info("%d target(s) from %s -> %s%s", len(targets), args.targets, config.BACKEND_URL,
             " (dry run)" if args.dry_run else "")
    try:
        # Targets run one after another. Each one fails on its own (pipeline.run_target
        # catches the error), so a broken site never stops the rest of the run.
        for target in targets:
            run_target(target, ctx)
    finally:
        fetcher.close()
        http.close()

    out = report.write()
    print("\n" + report.table() + "\n")
    tokens = sum(r.prompt_tokens + r.completion_tokens for r in report.results)
    log.info("report: %s (LLM tokens this run: %d)", out, tokens)
    if report.failed_targets:
        log.info("%d target(s) failed; re-run them with: python main.py --targets %s",
                 len(report.failed_targets), out / "failed.json")

    # Non-zero only when nothing worked, so one flaky site does not fail a scheduled run.
    worked = any(r.status in ("ok", "dry-run", "skipped") for r in report.results)
    return 0 if worked else 1


def post_fixtures(http: httpx.Client) -> int:
    """The old stub's behaviour, for frontend work with no network: post the 25 fixture events."""
    events = json.loads((config.CONTRACTS_DIR / "fixtures" / "events.json").read_text(encoding="utf-8"))
    try:
        totals = post_events(events, http)
    except IngestError as exc:
        log.error("%s", exc)
        return 1
    log.info("ingest response: 200 %s", json.dumps(totals, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
