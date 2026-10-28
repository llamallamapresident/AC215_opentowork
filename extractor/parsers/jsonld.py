"""schema.org Event markup (JSON-LD) embedded in a page.

The publisher's own structured data: exact, free, and no model involved. Any
site that emits it (Localist, many WordPress event plugins, Eventbrite, Luma)
can be read this way, which makes it the generic first choice for new sources
the crawler finds.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from normalize import Candidate, strip_html

# ----------------------------------------------------------------------------
# In plain words: event data hidden inside a web page
#
# Many sites put a machine-readable copy of each event in the page, for Google:
#
#     <script type="application/ld+json">
#       {"@type": "Event", "name": "CS Colloquium", "startDate": "2026-10-29T16:00-04:00", ...}
#     </script>
#
# We read those blocks instead of the visible text: exact and free. This is the
# first thing `parse: auto` tries on any new site.
# ----------------------------------------------------------------------------
_EVENT_TYPE = re.compile(r"(^|/|:)(\w*Event)$")

# schema.org Event subtypes that settle the category.
_TYPE_CATEGORY = {
    "EducationEvent": "academic", "ExhibitionEvent": "social", "Festival": "social",
    "FoodEvent": "social", "MusicEvent": "social", "ScreeningEvent": "social",
    "SocialEvent": "social", "SportsEvent": "social", "TheaterEvent": "social",
    "DanceEvent": "social", "ComedyEvent": "social", "LiteraryEvent": "academic",
}


def parse(html: str, base_url: str) -> list[Candidate]:
    soup = BeautifulSoup(html, "lxml")
    out: list[Candidate] = []
    for script in soup.find_all("script", type=re.compile(r"application/ld\+json", re.I)):
        for node in _walk(_loads(script.string or script.get_text())):
            if _is_event(node):
                candidate = _candidate(node, base_url)
                if candidate is not None:
                    out.append(candidate)
    return out


def _loads(text: str):
    text = (text or "").strip()
    text = re.sub(r"^<!--|-->$", "", text).strip()
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError:
        return None


def _walk(node):
    """Yield every dict in a JSON-LD document, including inside @graph and lists."""
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "subEvent", "event", "itemListElement", "item"):
            if key in node:
                yield from _walk(node[key])


def _types(node: dict) -> list[str]:
    value = node.get("@type") or []
    return [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)]


def _is_event(node: dict) -> bool:
    return any(_EVENT_TYPE.search(t) for t in _types(node)) and bool(node.get("startDate"))


def _first(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _text(value) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("name") or value.get("@value") or value.get("url")
    return str(value) if value not in (None, "") else None


def _url(value, base_url: str) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl") or value.get("@id")
    if not isinstance(value, str) or not value.strip():
        return None
    return urljoin(base_url, value.strip())


def _address(value) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        parts = [value.get(k) for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode")]
        return ", ".join(str(p) for p in parts if p) or None
    return _text(value)


def _float(value) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _candidate(node: dict, base_url: str) -> Candidate | None:
    title = _text(node.get("name"))
    if not title:
        return None

    tags: list[str] = []
    location_name = address = None
    lat = lng = None
    for place in node.get("location") if isinstance(node.get("location"), list) else [node.get("location")]:
        if isinstance(place, str):
            location_name = location_name or place
        elif isinstance(place, dict):
            if "VirtualLocation" in _types(place):
                tags.append("virtual")
                continue
            location_name = location_name or _text(place.get("name"))
            address = address or _address(place.get("address"))
            geo = place.get("geo") or {}
            lat = lat if lat is not None else _float(geo.get("latitude"))
            lng = lng if lng is not None else _float(geo.get("longitude"))

    mode = str(node.get("eventAttendanceMode") or "")
    if mode.endswith("OnlineEventAttendanceMode"):
        tags.append("virtual")
    elif mode.endswith("MixedEventAttendanceMode"):
        tags.append("hybrid")

    rsvp_url = None
    offers = node.get("offers")
    for offer in offers if isinstance(offers, list) else [offers]:
        if isinstance(offer, dict):
            rsvp_url = rsvp_url or _url(offer.get("url"), base_url)
            if str(offer.get("price", "")).strip() in ("0", "0.0", "0.00"):
                tags.append("free")
    if rsvp_url:
        tags.append("registration-required")

    keywords = node.get("keywords") or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in keywords.split(",")]

    return Candidate(
        method="jsonld",
        title=title,
        start=str(node["startDate"]),
        end=str(node["endDate"]) if node.get("endDate") else None,
        description=strip_html(_text(node.get("description"))),
        url=_url(node.get("url"), base_url),
        location_name=location_name,
        location_address=address,
        lat=lat,
        lng=lng,
        image_url=_url(node.get("image"), base_url),
        rsvp_url=rsvp_url,
        category=next((_TYPE_CATEGORY[t] for t in _types(node) if t in _TYPE_CATEGORY), None),
        tags=tags + [k for k in keywords if isinstance(k, str)],
        cancelled=str(node.get("eventStatus") or "").endswith("EventCancelled"),
        hints=[t for t in _types(node) if t != "Event"] + [k for k in keywords if isinstance(k, str)],
    )
