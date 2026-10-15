"""iCalendar (.ics) feeds.

The lowest common denominator: LibCal (Harvard Library), Localist, Tribe, and
most calendar software can export one. Each VEVENT becomes one Candidate.

Recurring events (RRULE) are read as their first occurrence only, with a
warning. None of the current feeds use RRULE (LibCal writes every occurrence
out), so expanding them is left until a source needs it.
"""
from __future__ import annotations

from datetime import date, datetime

from icalendar import Calendar

from fetch import Document, FetchError
from normalize import Candidate, iso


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
        description=_text(event, "DESCRIPTION"),
        url=_text(event, "URL"),
        location_name=_text(event, "LOCATION"),
        tags=categories,
        cancelled=(_text(event, "STATUS") or "").upper() == "CANCELLED",
        external_id=f"ics-{_text(event, 'UID')}" if _text(event, "UID") else None,
        hints=categories,
    )
    if event.get("RRULE"):
        candidate.warnings.append("recurring (RRULE); only the first occurrence was read")
    if candidate.external_id and event.get("RECURRENCE-ID"):
        candidate.external_id += f"@{_time(event.get('RECURRENCE-ID'))[0]}"
    return candidate
