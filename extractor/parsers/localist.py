"""Localist calendars, read through their public JSON API.

Many Harvard calendars (SEAS, HBS, and others) run on Localist. Their pages
carry schema.org JSON-LD too, but the API is better on every count: it pages
through every upcoming event rather than the first screen, gives each
occurrence a stable id, and says what the HTML does not (event type, whether
registration is required, in person or online, free or ticketed).

    GET {origin}/api/2/events?days=90&pp=100&page=N

A target's url can be the calendar root, or a full /api/2/events URL whose
query (for example a department or type filter) is kept.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import config
from fetch import Document, Fetcher, FetchError
from normalize import Candidate, strip_html

# ----------------------------------------------------------------------------
# In plain words: SEAS and HBS calendars
#
# Localist has a public JSON API. We ask for 90 days, 100 events per page, and
# keep asking until the API says there are no more pages. Each occurrence of an
# event has its own ID ("localist-<id>"), which becomes our stable external_id.
# Free, exact, no model needed.
# ----------------------------------------------------------------------------
API_PATH = "/api/2/events"

# Localist experience values, as tags.
_EXPERIENCE_TAGS = {"inperson": "in-person", "virtual": "virtual", "hybrid": "hybrid"}

# Localist event types (filters.event_types) that settle the category outright.
_TYPE_CATEGORY = [
    (re.compile(r"career|recruit|info session|networking|job|employer", re.I), "career"),
    (re.compile(r"lecture|seminar|colloqui|symposium|conference|talk|workshop|class|"
                r"academic|defense|research|reading", re.I), "academic"),
    (re.compile(r"social|reception|party|performance|concert|film|exhibit|arts|"
                r"sport|recreation|festival|food|tour|religious|community", re.I), "social"),
]


def looks_like_localist(html: str) -> bool:
    return "localist" in html.lower()


def api_url(target_url: str, page: int, days: int) -> str:
    parts = urlsplit(target_url)
    query = dict(parse_qsl(parts.query)) if parts.path.rstrip("/").endswith(API_PATH) else {}
    query.setdefault("days", str(days))
    query["pp"] = "100"
    query["page"] = str(page)
    return urlunsplit((parts.scheme, parts.netloc, API_PATH, urlencode(query), ""))


def fetch_pages(source_id: str, target_url: str, fetcher: Fetcher) -> list[Document]:
    """Every page of the API response, up to MAX_API_PAGES."""
    docs = []
    for page in range(1, config.MAX_API_PAGES + 1):
        doc = fetcher.get(source_id, api_url(target_url, page, config.LOOKAHEAD_DAYS), expect="json")
        try:
            payload = json.loads(doc.body)
        except json.JSONDecodeError as exc:
            raise FetchError(f"Localist API at {doc.url} did not return JSON") from exc
        if "events" not in payload:
            raise FetchError(f"{doc.url} is not a Localist events API response")
        docs.append(doc)
        info = payload.get("page") or {}
        if not info.get("total") or page >= int(info["total"]):
            break
    return docs


def parse(docs: list[Document], now: datetime) -> list[Candidate]:
    """One Candidate per occurrence (event instance) inside the lookahead window."""
    earliest = now - timedelta(days=config.PAST_DAYS)
    latest = now + timedelta(days=config.LOOKAHEAD_DAYS)
    seen: set[str] = set()
    out: list[Candidate] = []
    for doc in docs:
        for item in json.loads(doc.body).get("events", []):
            event = item.get("event") or {}
            if event.get("status") not in (None, "live") or event.get("private"):
                continue
            for wrapper in event.get("event_instances") or []:
                instance = wrapper.get("event_instance") or {}
                instance_id = str(instance.get("id") or "")
                if not instance_id or instance_id in seen or not instance.get("start"):
                    continue
                start = datetime.fromisoformat(instance["start"])
                if not (earliest <= start <= latest):
                    continue
                seen.add(instance_id)
                out.append(_candidate(event, instance, instance_id))
    return out


def _candidate(event: dict, instance: dict, instance_id: str) -> Candidate:
    types = [t.get("name", "") for t in (event.get("filters") or {}).get("event_types") or []]
    audiences = [t.get("name", "") for t in (event.get("filters") or {}).get("event_target_audience") or []]
    keywords = list(event.get("keywords") or []) + list(event.get("tags") or [])

    tags = types + keywords
    if event.get("experience") in _EXPERIENCE_TAGS:
        tags.append(_EXPERIENCE_TAGS[event["experience"]])
    if event.get("free"):
        tags.append("free")
    ticket_url = event.get("ticket_url") or None
    page_url = event.get("localist_url") or None
    if ticket_url or event.get("has_register"):
        tags.append("registration-required")
    if event.get("ticket_cost"):
        tags.append("ticketed")

    geo = event.get("geo") or {}
    address = event.get("address") or ", ".join(
        p for p in (geo.get("street"), geo.get("city"), geo.get("state"), geo.get("zip")) if p
    )
    name = event.get("location_name") or event.get("location") or None
    if name and event.get("room_number"):
        name = f"{name}, {event['room_number']}"

    category = None
    for regex, cat in _TYPE_CATEGORY:
        if any(regex.search(t) for t in types):
            category = cat
            break

    return Candidate(
        method="localist",
        title=event.get("title") or "",
        start=instance["start"],
        end=instance.get("end"),
        all_day=bool(instance.get("all_day")),
        description=event.get("description_text") or strip_html(event.get("description")),
        url=page_url,
        location_name=name,
        location_address=address or None,
        lat=_float(geo.get("latitude")),
        lng=_float(geo.get("longitude")),
        image_url=event.get("photo_url"),
        # Registration on the Localist page itself, or an external ticket link.
        rsvp_url=ticket_url or (page_url if event.get("has_register") else None),
        category=category,
        tags=tags,
        external_id=f"localist-{instance_id}",
        hints=types + audiences + keywords,
    )


def _float(value) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
