"""Raw snapshots of every fetched document, and change fingerprints.

Layout under CACHE_DIR:

    snapshots/<source_id>/<key>/<timestamp>.<ext>   the last SNAPSHOTS_KEPT bodies
    extractions/<source_id>/<key>.json               last LLM extraction + fingerprint of its input
    details/<source_id>/<key>.json                   what an event's own page added (details.py)
    state.json                                       when each target last succeeded
    runs/<timestamp>/                                written by report.py

Snapshots let `--offline` re-run extraction without touching the network, and
are the material for new regression tests. Extractions let a run reuse the
model's last answer when a page's text has not changed, so an unchanged page
costs no model call but its events are still validated and posted again.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


# ----------------------------------------------------------------------------
# In plain words: the extractor's memory between runs
#
# A "fingerprint" is the SHA-256 hash of a page's cleaned text: change one
# character and the fingerprint changes. That makes "has this page changed since
# last run?" a cheap string comparison.
#
#     run 1:  Career Services page 3 -> fingerprint a1b2... -> ask the model -> save answer
#     run 2:  same page, same text   -> fingerprint a1b2... -> reuse saved answer (no model call)
#     run 3:  a new event was added  -> fingerprint 9f8e... -> ask the model again
# ----------------------------------------------------------------------------
def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def url_key(url: str) -> str:
    """Short, filesystem-safe, stable name for a URL."""
    slug = re.sub(r"[^a-z0-9]+", "-", url.lower().split("://", 1)[-1]).strip("-")[:60]
    return f"{slug}-{sha256(url)[:8]}"


class Cache:
    def __init__(self, root: Path, keep: int = 5):
        self.root = Path(root)
        self.keep = keep
        self.state_path = self.root / "state.json"
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.state = {}

    # -- change detection -------------------------------------------------

    def _extraction_path(self, source_id: str, url: str) -> Path:
        return self.root / "extractions" / source_id / f"{url_key(url)}.json"

    def load_extraction(self, source_id: str, url: str, fingerprint: str) -> list[dict] | None:
        """The candidates extracted last time from content with this fingerprint, if any."""
        try:
            saved = json.loads(self._extraction_path(source_id, url).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        return saved["candidates"] if saved.get("fingerprint") == fingerprint else None

    def save_extraction(self, source_id: str, url: str, fingerprint: str, candidates: list[dict]) -> None:
        path = self._extraction_path(source_id, url)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, {"url": url, "fingerprint": fingerprint, "candidates": candidates})

    def _details_path(self, source_id: str, url: str) -> Path:
        return self.root / "details" / source_id / f"{url_key(url)}.json"

    def load_details(self, source_id: str, url: str) -> dict | None:
        """What details.py last read from an event's own page: fields, fingerprint, read_at."""
        try:
            return json.loads(self._details_path(source_id, url).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def save_details(self, source_id: str, url: str, saved: dict) -> None:
        path = self._details_path(source_id, url)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, {"url": url, **saved})

    def record_success(self, source_id: str, url: str, **details) -> None:
        self.state[f"{source_id} {url}"] = {
            "succeeded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **details,
        }
        _write_json(self.state_path, self.state)

    # -- snapshots --------------------------------------------------------

    def _snapshot_dir(self, source_id: str, url: str) -> Path:
        return self.root / "snapshots" / source_id / url_key(url)

    def save_snapshot(self, source_id: str, url: str, body: str, ext: str) -> Path:
        folder = self._snapshot_dir(source_id, url)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = folder / f"{stamp}.{ext}"
        path.write_text(body, encoding="utf-8")
        (folder / "url.txt").write_text(url + "\n", encoding="utf-8")
        for old in sorted(p for p in folder.iterdir() if p.name != "url.txt")[: -self.keep]:
            old.unlink(missing_ok=True)
        return path

    def latest_snapshot(self, source_id: str, url: str) -> Path | None:
        folder = self._snapshot_dir(source_id, url)
        if not folder.is_dir():
            return None
        snaps = sorted(p for p in folder.iterdir() if p.name != "url.txt")
        return snaps[-1] if snaps else None


# Write to a temporary file, then rename it over the real one. A rename is atomic,
# so if the process is killed mid-write the old file is still whole, never half-written.
def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
