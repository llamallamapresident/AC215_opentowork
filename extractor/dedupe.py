"""Remove repeats before posting, so each event is one card in the feed.

Two kinds, both seen in the live data on 2026-10-15:

Recurring series within one source. The Gazette's Trumba feed gives every day
of an exhibition, and every Morning Prayers, its own event ID: 30 copies of
"From Iran: A Visual Testimony", 22 of "Morning Prayers". LibCal does the same
for its Widener Library tour (33). Records from one source with the same title
and venue are collapsed into one: the next occurrence, tagged `recurring`,
with the other dates listed in its description. Its external_id is derived
from the title and venue rather than a date, so as dates pass the same row
moves forward instead of new rows piling up. A series of all-day occurrences or
of exhibition days is one multi-day event published a day at a time; it becomes
a single record spanning first to last day, tagged `multi-day`.

The same event published by two sources. The Gazette aggregates, so it repeats
some SEAS and Library events. Same title and same start minute across sources
counts as the same event; the first source in the run keeps it. targets.json
lists the Gazette last so that the more specific source wins. A run limited
with --only cannot see other sources and does not catch these.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

from tags import MAX_TAGS

# ----------------------------------------------------------------------------
# In plain words: one card per real event
#
# Pass 1, collapse_series (within one source). Toy example:
#
#     Morning Prayers @ Appleton Chapel  Tue Oct 20   \
#     Morning Prayers @ Appleton Chapel  Wed Oct 21    |  same title + venue
#     Morning Prayers @ Appleton Chapel  Thu Oct 22    |  = one series
#     Morning Prayers @ Appleton Chapel  Fri Oct 23   /
#         -> ONE card: Oct 20, tagged "recurring",
#            description + "Also on Wed Oct 21, Thu Oct 22, Fri Oct 23."
#            ID "series-<hash of title|venue>", so as days pass the same row moves forward.
#     (If every day is all-day or an exhibition, it becomes one multi-day span instead.)
#
# Pass 2, CrossSourceIndex (across sources): same title + same start minute from
# a later source is dropped. The Gazette runs last because it republishes events
# SEAS, HBS and the Library already gave us.
# ----------------------------------------------------------------------------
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


def is_span(group: list[dict]) -> bool:
    """A series that is really one multi-day event published one day at a time.

    All-day occurrences (Worldwide Week, listed by the Gazette and HBS once per day)
    and exhibitions (open daily, listed per day) read better as one event with a date
    range than as a "recurring" card. Timed series such as Morning Prayers stay series.
    """
    return all("all-day" in r["tags"] or "exhibition" in r["tags"] for r in group)


def merge_span(first: dict, group: list[dict]) -> None:
    """Turn the first occurrence into the whole span: start of the first day, end of the last."""
    last = group[-1]

    def end_of(r: dict) -> datetime:
        return datetime.fromisoformat(r["end_time"]) if r.get("end_time") else (
            datetime.fromisoformat(r["start_time"]) + timedelta(days=1))

    # Read before `first` is changed below. Gaps (closed on Mondays, say) are worth saying;
    # an unbroken run is just the date range. Only countable when every record is one day:
    # a record covering the whole range says nothing about which days in between are open.
    days = sorted({datetime.fromisoformat(r["start_time"]).date() for r in group})
    one_day_each = all(end_of(r) - datetime.fromisoformat(r["start_time"]) <= timedelta(days=1) for r in group)

    # The latest end, not the last occurrence's: the Gazette lists "From Iran" both as one
    # May-to-March record and as daily ones, and the daily ones stop at the feed's window.
    first["end_time"] = max(end_of(r) for r in group).isoformat(timespec="seconds")
    first["tags"] = [t for t in first["tags"] if t != "recurring"]
    if "multi-day" not in first["tags"]:
        first["tags"] = ["multi-day"] + first["tags"][: MAX_TAGS - 1]
    if one_day_each and (days[-1] - days[0]).days + 1 > len(days):
        note = f"Open on {len(days)} days between {_day(group[0]['start_time'])} and {_day(last['start_time'])}."
        first["description"] = f"{first['description']}\n\n{note}" if first.get("description") else note


# Group by series_key, e.g. "morning prayers|appleton chapel" (title + first two
# words of the venue, so "Gordon Hall" and "Gordon Hall, 106 Waterhouse" match).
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
        if is_span(group):
            merge_span(first, group)
            kept.append(first)
            dropped += [(r, "one day of a multi-day event; merged into a single span") for r in rest]
            continue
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
