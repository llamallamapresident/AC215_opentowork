import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from fetch import Document
from validate import Checker
import config

DATA = Path(__file__).parent / "data"
TZ = ZoneInfo("America/New_York")


def load(name: str) -> str:
    return (DATA / name).read_text(encoding="utf-8")


def doc(name: str, url: str, content_type: str) -> Document:
    return Document(url, load(name), content_type)


@pytest.fixture
def event_schema() -> dict:
    return json.loads(config.EVENT_SCHEMA_FILE.read_text(encoding="utf-8"))


def check_all(candidates, event_schema, now: datetime, *, source_id="test_source",
              listing_url="https://example.harvard.edu/events", default_category=None, page=None):
    checker = Checker(event_schema, now)
    return [
        checker.check(c, source_id=source_id, listing_url=listing_url, tz=TZ,
                      default_category=default_category,
                      extracted_at=now.isoformat(timespec="seconds"), page=page)
        for c in candidates
    ]


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def no_model_pacing(monkeypatch):
    """Tests call a fake gateway; no need to wait between calls."""
    monkeypatch.setattr(config, "LLM_MIN_INTERVAL_S", 0)
