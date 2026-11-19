"""Read targets in the contracts/target.schema.json format.

The crawler emits only the base fields (source_id, url, kind, geo_hint,
discovered_at). Everything the extractor adds on top is optional with a
default, so a crawler-emitted target works unchanged: it is fetched with httpx
and its parse method is detected from the page.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator

import config


@dataclass
class Target:
    source_id: str
    url: str
    kind: str = "html"
    geo_hint: object = None
    discovered_at: str | None = None
    name: str | None = None
    # The short name users see ("Harvard SEAS"), read by the backend and the frontend.
    # The extractor only carries it: every entry becomes a Target (load_targets, --heal's
    # trial run), and to_json writes it back into failed.json.
    label: str | None = None
    fetch: str = "httpx"         # httpx | playwright
    parse: str = "auto"          # auto | localist | jsonld | llm
    timezone: str = config.DEFAULT_TIMEZONE
    category: str | None = None  # used when the source itself does not say

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def to_json(self) -> dict:
        """Back to the targets.json shape, so failed targets can be re-run as a file."""
        out = {k: v for k, v in asdict(self).items() if v is not None}
        out.setdefault("geo_hint", None)
        return out


def load_targets(path: str | Path) -> list[Target]:
    raw = sys.stdin.read() if str(path) == "-" else Path(path).read_text(encoding="utf-8")
    items = json.loads(raw)
    if not isinstance(items, list):
        raise ValueError("targets file must be a JSON array")
    errors = validate_items(items)
    if errors:
        raise ValueError("invalid targets:\n  " + "\n  ".join(errors))

    return [Target(**item) for item in items]


def validate_items(items: list[dict]) -> list[str]:
    """Every problem with a list of targets in the targets.json shape; empty when valid.
    Also used on the targets discover.py writes for review, before they are saved."""
    schema = json.loads(config.TARGET_SCHEMA_FILE.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    errors = [
        f"targets[{i}] {'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
        for i, item in enumerate(items)
        for e in validator.iter_errors(item)
    ]
    for i, item in enumerate(items):
        try:
            ZoneInfo(item.get("timezone", config.DEFAULT_TIMEZONE))
        except Exception:
            errors.append(f"targets[{i}] timezone: unknown IANA zone {item.get('timezone')!r}")
    # One source may list several pages, but the same page twice is a mistake.
    seen = [(item.get("source_id"), item.get("url")) for item in items]
    errors += [f"duplicate target {s!r}" for s in sorted({s for s in seen if seen.count(s) > 1})]
    return errors
