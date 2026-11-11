"""What happened in a run, written down.

    CACHE_DIR/runs/<timestamp>/
        events.json      every accepted record, exactly as posted
        accepted.jsonl   one line per accepted record, with any warnings
        rejected.jsonl   one line per rejected candidate, with the reason; also the
                         repeats merged away by dedupe.py, with why
        failed.json      targets that failed, in targets.json format:
                         python main.py --targets <that file> re-runs just them
        summary.json     per-target outcome, counts, LLM token use, and the run's
                         provenance: run_id, the git commit, and hashes of the
                         targets file and event schema it ran with
                         (docs/data-versioning.md); plus any anomalies, targets
                         whose numbers look wrong next to their history (history.py)
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from targets import Target
from validate import Verdict


@dataclass
class TargetResult:
    source_id: str
    url: str
    method: str | None = None
    status: str = "pending"        # ok | skipped | failed | dry-run
    detail: str = ""
    candidates: int = 0
    accepted: int = 0
    rejected: int = 0
    merged: int = 0                # repeats folded into a recurring series or found in another source
    located: int = 0               # places given coordinates this run (geocode.py)
    inserted: int = 0
    updated: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class RunReport:
    root: Path
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    results: list[TargetResult] = field(default_factory=list)
    failed_targets: list[Target] = field(default_factory=list)

    def __post_init__(self):
        # The folder name is the run id. Every record posted in this run carries
        # the run's start as `extracted_at`, so a stored event points back here.
        self.run_id = self.started_at.strftime("%Y%m%dT%H%M%SZ")
        self.dir = Path(self.root) / "runs" / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self._events: list[dict] = []
        self.provenance: dict = {}
        # Targets whose numbers look wrong next to their own history (history.py).
        self.anomalies: list[dict] = []

    def _append(self, name: str, row: dict) -> None:
        with (self.dir / name).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    def record(self, target: Target, verdicts: list[Verdict], kept: list[dict],
               merged: list[tuple[dict, str]]) -> None:
        """kept: the records that will be posted. merged: accepted records dropped as repeats."""
        warnings = {id(v.record): v.warnings for v in verdicts if v.accepted}
        for record in kept:
            self._events.append(record)
            self._append("accepted.jsonl", {"record": record, "warnings": warnings.get(id(record), [])})
        for v in verdicts:
            if not v.accepted:
                c = v.candidate
                self._append("rejected.jsonl", {
                    "source_id": target.source_id,
                    "url": target.url,
                    "reasons": v.reasons,
                    "warnings": v.warnings,
                    "candidate": asdict(c) if c is not None else None,
                })
        for record, reason in merged:
            self._append("rejected.jsonl", {
                "source_id": target.source_id, "url": target.url, "reasons": [reason], "record": record,
            })

    def fail(self, target: Target, result: TargetResult, detail: str) -> None:
        result.status, result.detail = "failed", detail
        self.failed_targets.append(target)

    def write(self) -> Path:
        (self.dir / "events.json").write_text(
            json.dumps(self._events, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (self.dir / "failed.json").write_text(
            json.dumps([t.to_json() for t in self.failed_targets], indent=2) + "\n", encoding="utf-8")
        (self.dir / "summary.json").write_text(json.dumps({
            "run_id": self.run_id,
            "started_at": self.started_at.isoformat(timespec="seconds"),
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "provenance": self.provenance,
            "targets": [asdict(r) for r in self.results],
            "anomalies": self.anomalies,
        }, indent=2) + "\n", encoding="utf-8")
        return self.dir

    def table(self) -> str:
        rows = [("source", "method", "status", "found", "ok", "rejected", "merged", "new", "updated", "detail")]
        for r in self.results:
            rows.append((r.source_id, r.method or "-", r.status, str(r.candidates), str(r.accepted),
                         str(r.rejected), str(r.merged), str(r.inserted), str(r.updated), r.detail[:70]))
        widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
        return "\n".join(
            "  ".join(cell.ljust(w) for cell, w in zip(row[:-1], widths)) + "  " + row[-1]
            for row in rows
        )


# -- which code and data a run used -----------------------------------------------

def sha256_of(path: Path | str | None) -> str | None:
    """Hex digest of a file, or None when there is no file (targets from stdin)."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except (OSError, TypeError):
        return None


def git_commit() -> str | None:
    """The commit this code is from: GIT_COMMIT when set (the Docker image bakes it
    in at build time), else what git says about the checkout, else None."""
    value = os.environ.get("GIT_COMMIT", "").strip()
    if value and value != "unknown":
        return value
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             timeout=5, cwd=Path(__file__).resolve().parent)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def provenance(targets_path: str, event_schema_path: Path) -> dict:
    """What goes into summary.json as `provenance` (docs/data-versioning.md)."""
    from parsers import llm   # here, not at the top: llm imports nothing from report, but keep it lazy
    return {
        "git_commit": git_commit(),
        "targets_file": None if targets_path == "-" else str(targets_path),
        "targets_sha256": None if targets_path == "-" else sha256_of(targets_path),
        "event_schema_sha256": sha256_of(event_schema_path),
        # Which extraction prompt read the pages (parsers/llm.PROMPTS).
        "prompt_version": llm.PROMPT_VERSION,
    }
