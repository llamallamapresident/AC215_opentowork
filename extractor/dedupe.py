"""Remove repeats before posting, so each event is one card in the feed.

Two kinds, both seen in the live data on 2026-10-15:

Recurring series within one source. The Gazette's Trumba feed gives every day
of an exhibition, and every Morning Prayers, its own event ID: 30 copies of
"From Iran: A Visual Testimony", 22 of "Morning Prayers". LibCal does the same
for its Widener Library tour (33). Records from one source with the same title
and venue are collapsed into one: the next occurrence, tagged `recurring`,
with the other dates listed in its description. Its external_id is derived
from the title and venue rather than a date, so as dates pass the same row
moves forward instead of new rows piling up.

The same event published by two sources. The Gazette aggregates, so it repeats
some SEAS and Library events. Same title and same start minute across sources
counts as the same event; the first source in the run keeps it. targets.json
lists the Gazette last so that the more specific source wins. A run limited
with --only cannot see other sources and does not catch these.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from tags import MAX_TAGS

MAX_DATES_LISTED = 6


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def series_key(record: dict) -> str:
    """Title plus the first two words of the venue.

    Two words, not the whole venue: sources write one place several ways ("Gordon Hall"
    and "Gordon Hall, 106 Waterhouse"; the Peabody with and without its street), while
    the same title at a different place ("Online" against "Peabody Museum") stays apart.
    """
    venue = " ".join(_norm((record.get("location") or {}).get("name")).split()[:2])
    return f"{_norm(record['title'])}|{venue}"


def _day(iso: str) -> str:
    dt = datetime.fromisoformat(iso)
    return f"{dt:%a %b} {dt.day}"


def _time(iso: str) -> str:
    dt = datetime.fromisoformat(iso)
    return f" {dt.hour % 12 or 12}:{dt:%M} {'AM' if dt.hour < 12 else 'PM'}"


def collapse_series(records: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
    """(records with each series collapsed to its next occurrence, [(dropped record, reason)])."""
    groups: dict[str, list[dict]] = {}
    for record in records:
        groups.setdefault(series_key(record), []).append(record)

    kept: list[dict] = []
    dropped: list[tuple[dict, str]] = []
    for key, group in groups.items():
        group.sort(key=lambda r: r["start_time"])
        # The same event listed twice by one source (once per room, say): same start time.
        unique: list[dict] = []
        for record in group:
            if unique and unique[-1]["start_time"] == record["start_time"]:
                dropped.append((record, "listed twice by this source at the same time"))
            else:
                unique.append(record)
        group = unique
        if len(group) == 1:
            kept.append(group[0])
            continue
        first, rest = group[0], group[1:]
        first["external_id"] = "series-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
        if "recurring" not in first["tags"]:
            first["tags"] = (first["tags"][: MAX_TAGS - 1]) + ["recurring"]
        # A day with more than one session lists each with its time ("Thu Nov 5 4:00 PM").
        days = [_day(r["start_time"]) for r in group]
        dates = [_day(r["start_time"]) + (_time(r["start_time"]) if days.count(day) > 1 else "")
                 for r, day in zip(rest, days[1:])]
        listed = ", ".join(dates[:MAX_DATES_LISTED])
        more = len(dates) - MAX_DATES_LISTED
        note = f"Also on {listed}" + (f", and {more} more dates through {dates[-1]}." if more > 0 else ".")
        first["description"] = f"{first['description']}\n\n{note}" if first.get("description") else note
        kept.append(first)
        dropped += [(r, f"repeat of a recurring series; kept the next date ({_day(first['start_time'])})")
                    for r in rest]
    kept.sort(key=lambda r: r["start_time"])
    return kept, dropped


class CrossSourceIndex:
    """Remembers every event posted in this run, to drop the same event from a later source."""

    def __init__(self):
        self._seen: dict[tuple[str, str], str] = {}

    @staticmethod
    def _key(record: dict) -> tuple[str, str]:
        start = datetime.fromisoformat(record["start_time"]).astimezone(timezone.utc)
        return _norm(record["title"]), start.strftime("%Y-%m-%dT%H:%M")

    def filter(self, records: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
        kept: list[dict] = []
        dropped: list[tuple[dict, str]] = []
        for record in records:
            other = self._seen.get(self._key(record))
            if other and other != record["source_id"]:
                dropped.append((record, f"same event already posted from {other}"))
            else:
                kept.append(record)
        for record in kept:
            self._seen.setdefault(self._key(record), record["source_id"])
        return kept, dropped
