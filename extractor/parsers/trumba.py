"""Trumba calendars, read through their JSON feed.

The Harvard Gazette's central calendar (news.harvard.edu/.../events-calendar)
is built in the browser from a Trumba "spud", so its HTML has no events. The
feed behind it is public and covers dozens of Harvard units (museums,
Radcliffe, the arts, centers), including several whose own sites block bots:

    GET https://www.trumba.com/calendars/<webName>.json?startdate=YYYYMMDD&days=N

A target's url is that feed URL; startdate and days are filled in per run.
The feed stops at 1000 records, which the Gazette reaches in about two months,
so the window is capped at FEED_DAYS and a full response is logged as cut off.

Times come without an offset ("2026-10-16T19:00:00") next to a separate
"startTimeZoneOffset" ("-0400"); the two are joined here. A recurring event
(an exhibition open every day) repeats its eventID once per occurrence; only
the earliest upcoming occurrence is kept, so the feed gets one card per event
and the row moves forward as dates pass.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import config
from fetch import Document, Fetcher, FetchError
from normalize import Candidate, clean_text, strip_html

log = logging.getLogger("extractor")

_HREF = re.compile(r'href="([^"]+)"')

# ----------------------------------------------------------------------------
# In plain words: the Harvard Gazette calendar
#
# The Gazette's page draws its calendar in the browser, so the HTML has no events.
# The JSON feed behind it does. It covers ~77 Harvard units, including sites that
# block bots, which is why it is our widest source. It stops at 1000 records, so
# we only ask for 30 days.
# Toy example of the time fix below:
#     "startDateTime": "2026-10-16T19:00:00" + "startTimeZoneOffset": "-0400"
#     -> "2026-10-16T19:00:00-04:00"
# ----------------------------------------------------------------------------
FEED_DAYS = 30
FEED_LIMIT = 1000


def feed_url(target_url: str, now: datetime) -> str:
    parts = urlsplit(target_url)
    query = dict(parse_qsl(parts.query))
    query["startdate"] = now.strftime("%Y%m%d")
    query["days"] = str(min(config.LOOKAHEAD_DAYS, FEED_DAYS))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def fetch(source_id: str, target_url: str, fetcher: Fetcher, now: datetime) -> Document:
    doc = fetcher.get(source_id, feed_url(target_url, now), expect="json")
    try:
        payload = json.loads(doc.body)
    except json.JSONDecodeError as exc:
        raise FetchError(f"Trumba feed at {doc.url} did not return JSON") from exc
    if not isinstance(payload, list):
        raise FetchError(f"{doc.url} is not a Trumba JSON feed")
    if len(payload) >= FEED_LIMIT:
        log.warning("%s: Trumba feed returned %d records, its limit; later events are cut off",
                    source_id, len(payload))
    return doc


def parse(doc: Document) -> list[Candidate]:
    by_id: dict[str, Candidate] = {}
    for item in json.loads(doc.body):
        event_id = str(item.get("eventID") or "")
        if not event_id or not item.get("startDateTime"):
            continue
        candidate = _candidate(item, event_id)
        if event_id not in by_id or candidate.start < by_id[event_id].start:
            by_id[event_id] = candidate
    return list(by_id.values())


def _with_offset(value: str | None, offset: str | None) -> str | None:
    if not value:
        return None
    if offset and re.fullmatch(r"[+-]\d{4}", offset):
        return f"{value}{offset[:3]}:{offset[3:]}"
    return value


def _link(html: str | None) -> str | None:
    match = _HREF.search(html or "")
    return clean_text(match.group(1)) if match else None


def _candidate(item: dict, event_id: str) -> Candidate:
    fields = {f.get("label", ""): clean_text(strip_html(f.get("value"))) or ""
              for f in item.get("customFields") or []}
    classes = [c.strip() for c in fields.get("Gazette Classification", "").split(",") if c.strip()]

    tags = list(classes)
    location_type = (item.get("locationType") or "").lower()
    if location_type == "online":
        tags.append("virtual")
    elif location_type == "hybrid":
        tags.append("hybrid")
    elif location_type == "in-person":
        tags.append("in-person")
    cost = fields.get("Cost", "")
    if re.match(r"(?i)^\s*free\b", cost):
        tags.append("free")
    elif cost and re.search(r"\$\d", cost):
        tags.append("ticketed")
    if fields.get("Harvard Key Required", "").lower() == "yes":
        tags.append("harvard-id-required")
    ticket = _link(fields.get("Ticket Web Link")) or (
        fields.get("Ticket Web Link") if (fields.get("Ticket Web Link") or "").startswith("http") else None)
    if ticket:
        tags.append("registration-required")

    # Trumba puts the venue name, street, and city on separate lines.
    parts = re.split(r"(?i)<br\s*/?>", item.get("location") or "")
    lines = [line for line in (clean_text(strip_html(p), single_line=True) for p in parts) if line]
    image = item.get("detailImage") or item.get("eventImage") or {}

    return Candidate(
        method="trumba",
        title=item.get("title") or "",
        start=_with_offset(item["startDateTime"], item.get("startTimeZoneOffset")),
        end=_with_offset(item.get("endDateTime"), item.get("endTimeZoneOffset")),
        all_day=bool(item.get("allDay")),
        description=strip_html(item.get("description")),
        url=_link(item.get("webLink")) or item.get("permaLinkUrl"),
        location_name=lines[0] if lines else None,
        location_address=", ".join(lines[1:]) or None,
        image_url=image.get("url") if isinstance(image, dict) else None,
        rsvp_url=ticket,
        tags=tags,
        cancelled=bool(item.get("canceled")),
        external_id=f"trumba-{event_id}",
        hints=classes + [fields.get("Programming Series", "")],
    )
