"""A local, on-disk cache of upstream answers: a model call made once is never paid twice.

Off unless LLM_CACHE_DIR is set. Compose sets it to a folder on the host
(`.cache/llm-service` in the repo, gitignored) so it survives `docker compose
down -v`; the cluster leaves it unset and always asks the model. Only live
upstream answers are stored, never stub output and never an answer that failed
validation, so the cache can only ever replay something the model really said.

    embed   one file per (model, dimensions, text): the vector, after the
            gateway's dimension and norm checks. Embeddings are deterministic,
            so a hit is exactly what the upstream would have returned.
    chat    one file per (model, messages, schema, JSON mode, temperature,
            max tokens, thinking level): the validated reply text. The same
            request gets the same reply back, which is what local re-runs want.

The provider is not part of a key: Vertex and AI Studio serve the same models
and return identical vectors (docs/decisions/0004-vertex-ai.md), so switching
between them keeps the cache. A different model is a different key.

Files are written to a temporary name and renamed into place, so a crash mid-
write never leaves a half-written entry, and a write failure only logs: the
cache must never fail a request. Delete the folder to start over.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

log = logging.getLogger("llm-service.cache")


class Cache:
    def __init__(self, root: str | None):
        self.root: Path | None = None
        self.hits = 0
        self.misses = 0
        self._lock = threading.Lock()
        if root:
            try:
                Path(root).mkdir(parents=True, exist_ok=True)
                self.root = Path(root)
            except OSError as exc:
                log.warning("response cache disabled, cannot use %s: %s", root, exc)

    @property
    def enabled(self) -> bool:
        return self.root is not None

    @staticmethod
    def key(*parts) -> str:
        blob = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _path(self, kind: str, key: str) -> Path:
        return self.root / kind / key[:2] / f"{key}.json"

    def get(self, kind: str, key: str):
        """The stored value, or None. Counts a hit or a miss."""
        if self.root is None:
            return None
        try:
            with open(self._path(kind, key), encoding="utf-8") as fh:
                value = json.load(fh)
        except (OSError, ValueError):
            value = None
        with self._lock:
            if value is None:
                self.misses += 1
            else:
                self.hits += 1
        return value

    def put(self, kind: str, key: str, value) -> None:
        if self.root is None:
            return
        path = self._path(kind, key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(value, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError as exc:
            log.warning("could not write cache entry %s: %s", path, exc)

    def stats(self) -> dict:
        return {"cache": "on" if self.enabled else "off", "cache_hits": self.hits,
                "cache_misses": self.misses}
