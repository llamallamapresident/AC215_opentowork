"""What happened in a run, written down.

    CACHE_DIR/runs/<timestamp>/
        events.json      every accepted record, exactly as posted
        accepted.jsonl   one line per accepted record, with any warnings
        rejected.jsonl   one line per rejected candidate, with the reason
        failed.json      targets that failed, in targets.json format:
                         python main.py --targets <that file> re-runs just them
        summary.json     per-target outcome, counts, and LLM token use
"""
from __future__ import annotations

import json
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
        self.dir = Path(self.root) / "runs" / self.started_at.strftime("%Y%m%dT%H%M%SZ")
        self.dir.mkdir(parents=True, exist_ok=True)
        self._events: list[dict] = []

    def _append(self, name: str, row: dict) -> None:
        with (self.dir / name).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    def record_verdicts(self, target: Target, verdicts: list[Verdict]) -> None:
        for v in verdicts:
            if v.accepted:
                self._events.append(v.record)
                self._append("accepted.jsonl", {"record": v.record, "warnings": v.warnings})
            else:
                c = v.candidate
                self._append("rejected.jsonl", {
                    "source_id": target.source_id,
                    "url": target.url,
                    "reasons": v.reasons,
                    "warnings": v.warnings,
                    "candidate": asdict(c) if c is not None else None,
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
            "started_at": self.started_at.isoformat(timespec="seconds"),
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "targets": [asdict(r) for r in self.results],
        }, indent=2) + "\n", encoding="utf-8")
        return self.dir

    def table(self) -> str:
        rows = [("source", "method", "status", "found", "ok", "rejected", "new", "updated", "detail")]
        for r in self.results:
            rows.append((r.source_id, r.method or "-", r.status, str(r.candidates), str(r.accepted),
                         str(r.rejected), str(r.inserted), str(r.updated), r.detail[:70]))
        widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
        return "\n".join(
            "  ".join(cell.ljust(w) for cell, w in zip(row[:-1], widths)) + "  " + row[-1]
            for row in rows
        )
