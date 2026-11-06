"""Each source's run history, and whether its latest run looks broken.

    CACHE_DIR/history/<source_id>.jsonl    one line per target per run that read it

Every normal run (not --offline, which replays old pages) appends one line per
target. After the run, each target's latest line is compared with the median of
its previous HISTORY_WINDOW usable runs (same source_id and URL; one source can
list several pages). A target is flagged when:

- it failed, after succeeding before;
- its accepted events fell by ANOMALY_DROP or more (0.5: half lost), from a
  baseline of at least ANOMALY_MIN_BASELINE events;
- its rejection rate (rejected / found) rose ANOMALY_REJECT_SPIKE or more
  above the baseline rate (0.3: thirty points);
- its parse method changed (parse=auto switching from jsonld to llm means the
  page lost its Event markup).

A flag is only a log line and a note in summary.json. Nothing is changed:
`python main.py --heal <source_id>` proposes a fix, for a person to review.

Runs that were skipped (llm-service in stub mode) say nothing about the
source and are ignored. A source needs HISTORY_MIN_RUNS usable runs before it
is judged, so a new source is never flagged on its first runs.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median

import config

USABLE = ("ok", "dry-run")


@dataclass
class Anomaly:
    source_id: str
    reasons: list[str]
    latest: dict
    baseline: dict          # medians over the runs compared with

    def to_json(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        return "; ".join(self.reasons)


def _path(root: Path, source_id: str) -> Path:
    return Path(root) / "history" / f"{source_id}.jsonl"


def append(root: Path, run_id: str, result) -> dict:
    """Record one target's outcome (a report.TargetResult) for this run."""
    row = {
        "run_id": run_id,
        "url": result.url,
        "status": result.status,
        "method": result.method,
        "candidates": result.candidates,
        "accepted": result.accepted,
        "rejected": result.rejected,
    }
    path = _path(root, result.source_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    return row


def load(root: Path, source_id: str) -> list[dict]:
    """Oldest first. A missing file is an empty history; unreadable lines are skipped."""
    path = _path(root, source_id)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _rate(row: dict) -> float:
    return row["rejected"] / row["candidates"] if row.get("candidates") else 0.0


def assess(rows: list[dict], source_id: str = "") -> Anomaly | None:
    """Is the latest run out of line with the ones before it? None when it is not, or
    when there is too little history to say."""
    rows = [r for r in rows if r.get("status") != "skipped"]
    if len(rows) < 2:
        return None
    latest, earlier = rows[-1], rows[:-1]
    baseline_rows = [r for r in earlier if r.get("status") in USABLE][-config.HISTORY_WINDOW:]
    if len(baseline_rows) < config.HISTORY_MIN_RUNS:
        return None

    base_accepted = median(r["accepted"] for r in baseline_rows)
    base_rate = median(_rate(r) for r in baseline_rows)
    methods = [r.get("method") for r in baseline_rows if r.get("method")]
    base_method = max(set(methods), key=methods.count) if methods else None
    baseline = {"runs": len(baseline_rows), "accepted": base_accepted,
                "rejection_rate": round(base_rate, 3), "method": base_method}

    reasons: list[str] = []
    if latest.get("status") == "failed":
        reasons.append("failed this run, after succeeding before")
    elif latest.get("status") in USABLE:
        if (base_accepted >= config.ANOMALY_MIN_BASELINE
                and latest["accepted"] <= base_accepted * (1 - config.ANOMALY_DROP)):
            reasons.append(f"accepted events fell to {latest['accepted']} from a usual {base_accepted:g}")
        rate = _rate(latest)
        if latest.get("candidates") and rate - base_rate >= config.ANOMALY_REJECT_SPIKE:
            reasons.append(f"rejection rate rose to {rate:.0%} from a usual {base_rate:.0%}")
        if base_method and latest.get("method") and latest["method"] != base_method:
            reasons.append(f"parse method changed from {base_method} to {latest['method']}")
    if not reasons:
        return None
    return Anomaly(source_id=source_id, reasons=reasons, latest=latest, baseline=baseline)


def record_run(root: Path, run_id: str, results) -> list[Anomaly]:
    """Append every result of a run, then assess each source. Returns the anomalies."""
    anomalies = []
    for result in results:
        append(root, run_id, result)
        rows = [r for r in load(root, result.source_id) if r.get("url") == result.url]
        found = assess(rows, result.source_id)
        if found is not None:
            anomalies.append(found)
    return anomalies
