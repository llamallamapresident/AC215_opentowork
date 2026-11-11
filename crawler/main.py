"""Crawler: find pages that list events, and write them as extractor targets.

    python main.py                       crawl from seeds.json, write out/candidates.json
    python main.py --max-pages 50        a smaller crawl
    python main.py --seeds my-seeds.json --out some/dir

Writes, under OUT_DIR (crawler/out/):

    candidates.json   new event listings, in the contracts/target.schema.json format
    report.json       every page read, why it was or was not a listing, and the budget used

Hosts the extractor already reads (targets.json) or has a proposal for
(extractor/pending/) are not proposed again. candidates.json goes next to
the extractor, which checks each page and writes a proposal for review:

    cd ../extractor && uv run python main.py --discover-from ../crawler/out/candidates.json

Scheduled every two weeks by .github/workflows/crawl.yml. See README.md.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

import config
from crawl import Seeds, crawl, known_hosts, report, select, to_targets
from fetch import Fetcher

log = logging.getLogger("crawler")


def validate(targets: list[dict]) -> list[str]:
    schema = json.loads(config.TARGET_SCHEMA_FILE.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    return [f"{t.get('source_id')}: {e.message}" for t in targets for e in validator.iter_errors(t)]


def run(*, seeds_file: Path, out_dir: Path, fetcher: Fetcher, now: datetime | None = None) -> dict:
    """One crawl, start to finish. Returns the report (also written to out_dir)."""
    now = now or datetime.now(timezone.utc)
    seeds = Seeds.load(seeds_file)
    skip = known_hosts(config.TARGETS_FILE, config.PENDING_DIR, config.REJECTED_FILE)
    result = crawl(seeds, fetcher, skip_hosts=skip)
    chosen = select(result.listings, skip_hosts=skip, ignore_hosts=seeds.ignore_hosts)

    taken = set()
    try:
        taken = {t.get("source_id") for t in json.loads(config.TARGETS_FILE.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError):
        pass
    targets = to_targets(chosen, now=now, taken_ids=taken)
    errors = validate(targets)
    if errors:   # a bug in the crawler, never the site: refuse to hand on bad targets
        raise ValueError("crawler produced invalid targets:\n  " + "\n  ".join(errors))

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "candidates.json").write_text(json.dumps(targets, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = report(result, chosen, targets, now=now)
    (out_dir / "report.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", default=str(config.SEEDS_FILE), help="seeds JSON file")
    parser.add_argument("--out", default=str(config.OUT_DIR), help="output folder")
    parser.add_argument("--max-pages", type=int, help=f"page budget (default MAX_PAGES={config.MAX_PAGES})")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[crawler] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.max_pages:
        config.MAX_PAGES = args.max_pages

    fetcher = Fetcher()
    try:
        summary = run(seeds_file=Path(args.seeds), out_dir=Path(args.out), fetcher=fetcher)
    finally:
        fetcher.close()

    print(f"\n{summary['pages']} pages in {summary['seconds']:g}s ({summary['errors']} errors; "
          f"stopped: {summary['stopped']}); {summary['listings_found']} listings, "
          f"{summary['candidates']} new candidates:")
    for c in summary["chosen"]:
        print(f"  {c['score']:>5}  {c['source_id']:<32} {c['url']}  ({c['why']})")
    print(f"\nwritten to {Path(args.out) / 'candidates.json'}; next: "
          "cd extractor && uv run python main.py --discover-from ../crawler/out/candidates.json\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
