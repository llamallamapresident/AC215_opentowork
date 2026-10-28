"""iCalendar (.ics) feeds.

The lowest common denominator: LibCal (Harvard Library), Localist, Tribe, and
most calendar software can export one. Each VEVENT becomes one Candidate.

Recurring events (RRULE) are read as their first occurrence only, with a
warning. None of the current feeds use RRULE (LibCal writes every occurrence
out), so expanding them is left until a source needs it.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from icalendar import Calendar

from fetch import Document, FetchError
from normalize import Candidate, iso


# ----------------------------------------------------------------------------
# In plain words: calendar files (.ics), used for Harvard Library
#
# An .ics file is the format you import into Google/Apple Calendar. Each VEVENT
# block (SUMMARY = title, DTSTART = start, LOCATION, UID...) becomes one Candidate.
# Its UID becomes the stable ID: "ics-<UID>".
# ----------------------------------------------------------------------------
def parse(doc: Document) -> list[Candidate]:
    try:
        calendar = Calendar.from_ical(doc.body)
    except ValueError as exc:
        raise FetchError(f"{doc.url} is not a valid iCalendar feed: {exc}") from exc
    out: list[Candidate] = []
    for event in calendar.walk("VEVENT"):
        candidate = _candidate(event)
        if candidate is not None:
            out.append(candidate)
    return out


def _time(value) -> tuple[str | None, bool]:
    """(ISO string, is_date_only). Floating times stay naive; normalize.py attaches the target zone."""
    if value is None:
        return None, False
    dt = value.dt
    if isinstance(dt, datetime):
        return (iso(dt) if dt.tzinfo else dt.isoformat(timespec="seconds")), False
    if isinstance(dt, date):
        return dt.isoformat(), True
    return None, False


def _text(event, key: str) -> str | None:
    value = event.get(key)
    return str(value) if value not in (None, "") else None


# LibCal starts some descriptions with its registration button's label.
_BUTTON_LINE = re.compile(r"^\s*(begin registration|register( now| here)?|rsvp)\s*\n+", re.I)
# LibCal marks online sessions in the title, "... (Online)", and leaves LOCATION empty.
_ONLINE_TITLE = re.compile(r"\((online|virtual|zoom)\)\s*$", re.I)


def _dedupe_parts(place: str | None) -> str | None:
    """LibCal joins building and room, and repeats a building with no room: "Widener Library, Widener Library"."""
    if not place:
        return None
    parts: list[str] = []
    for part in (p.strip() for p in place.split(",")):
        if part and part.lower() not in (p.lower() for p in parts):
            parts.append(part)
    return ", ".join(parts) or None


def _candidate(event) -> Candidate | None:
    start, all_day = _time(event.get("DTSTART"))
    title = _text(event, "SUMMARY")
    if not start or not title:
        return None
    end, _ = _time(event.get("DTEND"))
    categories = []
    for group in event.get("CATEGORIES", []) if isinstance(event.get("CATEGORIES"), list) else [event.get("CATEGORIES")]:
        if group is not None:
            categories += [str(c) for c in getattr(group, "cats", [group])]
    candidate = Candidate(
        method="ics",
        title=title,
        start=start,
        end=end,
        all_day=all_day,
        description=_BUTTON_LINE.sub("", _text(event, "DESCRIPTION") or "") or None,
        url=_text(event, "URL"),
        location_name=_dedupe_parts(_text(event, "LOCATION")),
        tags=categories,
        cancelled=(_text(event, "STATUS") or "").upper() == "CANCELLED",
        external_id=f"ics-{_text(event, 'UID')}" if _text(event, "UID") else None,
        hints=categories,
    )
    if _ONLINE_TITLE.search(title) or (candidate.location_name or "").lower() in ("online", "zoom", "virtual"):
        candidate.tags.append("virtual")
        candidate.location_name = candidate.location_name or "Online"
    if event.get("RRULE"):
        candidate.warnings.append("recurring (RRULE); only the first occurrence was read")
    if candidate.external_id and event.get("RECURRENCE-ID"):
        candidate.external_id += f"@{_time(event.get('RECURRENCE-ID'))[0]}"
    return candidate
