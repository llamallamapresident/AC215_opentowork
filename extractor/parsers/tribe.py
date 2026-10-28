"""WordPress sites running The Events Calendar ("Tribe"), through its REST API.

A common WordPress events plugin (Harvard Chan School, Kempner Institute,
CMSA, Harvard Square). It exposes:

    GET {origin}/wp-json/tribe/events/v1/events?per_page=50&start_date=...&end_date=...

and pages through next_rest_url. Times are read from utc_start_date, which is
unambiguous, and shown in the event's own time zone.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import config
from fetch import Document, Fetcher, FetchError
from normalize import Candidate, iso, strip_html

# ----------------------------------------------------------------------------
# In plain words: WordPress 'The Events Calendar' sites
#
# Same idea as Localist: a public JSON API, paged with next_rest_url. Tested, but
# no active source uses it yet: the sites that run it (HSPH, Kempner) block Python
# clients, and we do not disguise ours.
# ----------------------------------------------------------------------------
API_PATH = "/wp-json/tribe/events/v1/events"


def api_url(target_url: str, now: datetime) -> str:
    parts = urlsplit(target_url)
    query = dict(parse_qsl(parts.query)) if API_PATH in parts.path else {}
    query.setdefault("start_date", (now - timedelta(days=config.PAST_DAYS)).strftime("%Y-%m-%d"))
    query.setdefault("end_date", (now + timedelta(days=config.LOOKAHEAD_DAYS)).strftime("%Y-%m-%d"))
    query["per_page"] = "50"
    return urlunsplit((parts.scheme, parts.netloc, API_PATH, urlencode(query), ""))


def fetch_pages(source_id: str, target_url: str, fetcher: Fetcher, now: datetime) -> list[Document]:
    docs: list[Document] = []
    url = api_url(target_url, now)
    for _ in range(config.MAX_API_PAGES):
        doc = fetcher.get(source_id, url, expect="json")
        try:
            payload = json.loads(doc.body)
        except json.JSONDecodeError as exc:
            raise FetchError(f"Tribe API at {doc.url} did not return JSON") from exc
        if not isinstance(payload, dict) or "events" not in payload:
            raise FetchError(f"{doc.url} is not a Tribe events API response")
        docs.append(doc)
        url = payload.get("next_rest_url")
        if not url:
            break
    return docs


def parse(docs: list[Document]) -> list[Candidate]:
    seen: set[str] = set()
    out: list[Candidate] = []
    for doc in docs:
        for event in json.loads(doc.body).get("events", []):
            event_id = str(event.get("id") or "")
            if not event_id or event_id in seen or event.get("hide_from_listings"):
                continue
            if event.get("status") not in (None, "publish"):
                continue
            seen.add(event_id)
            out.append(_candidate(event, event_id))
    return out


def _time(event: dict, which: str) -> str | None:
    """utc_<which>_date in the event's zone; falls back to the local <which>_date."""
    utc_value = event.get(f"utc_{which}_date")
    try:
        tz = ZoneInfo(event.get("timezone") or config.DEFAULT_TIMEZONE)
    except Exception:
        tz = ZoneInfo(config.DEFAULT_TIMEZONE)
    if utc_value:
        dt = datetime.fromisoformat(utc_value).replace(tzinfo=timezone.utc).astimezone(tz)
        return iso(dt)
    return event.get(f"{which}_date")


def _candidate(event: dict, event_id: str) -> Candidate:
    venue = event.get("venue") if isinstance(event.get("venue"), dict) else {}
    categories = [c.get("name", "") for c in event.get("categories") or [] if isinstance(c, dict)]
    tags = [t.get("name", "") for t in event.get("tags") or [] if isinstance(t, dict)]
    address = ", ".join(str(venue[k]) for k in ("address", "city", "stateprovince", "zip") if venue.get(k))
    image = event.get("image") if isinstance(event.get("image"), dict) else {}
    cost = str(event.get("cost") or "")

    extra_tags = []
    if cost.strip().lower() == "free":
        extra_tags.append("free")
    elif cost.strip():
        extra_tags.append("ticketed")

    return Candidate(
        method="tribe",
        title=strip_html(event.get("title")) or "",
        start=_time(event, "start"),
        end=_time(event, "end"),
        all_day=bool(event.get("all_day")),
        description=strip_html(event.get("description")) or strip_html(event.get("excerpt")),
        url=event.get("url"),
        location_name=venue.get("venue") or None,
        location_address=address or None,
        lat=_float(venue.get("geo_lat")),
        lng=_float(venue.get("geo_lng")),
        image_url=(image.get("sizes", {}).get("large") or {}).get("url") or image.get("url"),
        # Not event["website"]: it is a generic "more info" link, not a sign-up link.
        tags=categories + tags + extra_tags,
        external_id=f"tribe-{event_id}",
        hints=categories + tags,
    )


def _float(value) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
