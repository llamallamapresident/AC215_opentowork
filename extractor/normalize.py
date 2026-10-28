"""Turn what a parser found (a Candidate) into an event.schema.json record.

Everything that must be right regardless of how an event was read lives here:
time zones, stable IDs, category, tags, and text cleanup. Parsers only report
what the source says.
"""
from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from tags import tag_event

# ----------------------------------------------------------------------------
# In plain words: from rough draft to final record
#
# A Candidate is the rough draft: the event exactly as one parser read it, in
# that source's own format. to_event() turns any Candidate, from any parser,
# into the one shape the backend accepts (contracts/event.schema.json):
#
#     Candidate(title, start="2026-11-04T18:00", url=..., hints=[...])
#         |  parse_time        attach the right time zone and DST offset
#         |  make_external_id  give it a stable ID so re-runs update, not duplicate
#         |  guess_category    career / academic / social / other
#         |  tag_event         tags from a fixed vocabulary (tags.py)
#         v
#     {"source_id", "external_id", "title", "start_time": "2026-11-04T18:00:00-05:00", ...}
#
# Parsers only report what the source says; every rule that must be the same for
# all sources lives here.
# ----------------------------------------------------------------------------
# How much each method is trusted before warnings are subtracted.
BASE_CONFIDENCE = {"localist": 0.98, "trumba": 0.97, "tribe": 0.97, "ics": 0.95, "jsonld": 0.95, "llm": 0.75}
WARNING_PENALTY = 0.1


@dataclass
class Candidate:
    """One event as a parser read it, before normalization.

    start/end are strings exactly as the source gave them: ISO 8601 with an
    offset, a local wall-clock time without one, or a bare date.
    """
    method: str                       # localist | trumba | tribe | ics | jsonld | llm
    title: str
    start: str
    end: str | None = None
    description: str | None = None
    url: str | None = None            # the event's own page
    location_name: str | None = None
    location_address: str | None = None
    lat: float | None = None
    lng: float | None = None
    image_url: str | None = None
    rsvp_url: str | None = None
    category: str | None = None
    tags: list[str] = field(default_factory=list)
    external_id: str | None = None    # when the source has its own stable id
    all_day: bool = False
    cancelled: bool = False
    # Text the source labels the event with (event types, keywords), used to guess category.
    hints: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# -- text -----------------------------------------------------------------

_INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)


def clean_text(value: str | None, *, single_line: bool = False) -> str | None:
    if value is None:
        return None
    text = html.unescape(str(value)).translate(_INVISIBLE)
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\xa0", " ")
    if single_line:
        text = re.sub(r"\s+", " ", text)
    else:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", text)
    text = text.strip()
    return text or None


def strip_html(value: str | None) -> str | None:
    if not value:
        return None
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", value)
    text = re.sub(r"<[^>]+>", "", text)
    return clean_text(text)


# -- time -----------------------------------------------------------------

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# Toy example (a real mismatch from our eval): an HKS talk on Nov 4 at 6 pm.
#   The model, asked for offsets, wrote 18:00-04:00. But daylight saving ended Nov 1,
#   so Boston is -05:00 that day. Now the model only gives "2026-11-04T18:00" and
#   this function attaches America/New_York, giving 2026-11-04T18:00:00-05:00.
#   Feeds (Localist, Trumba...) are trusted: their offsets are kept.
def parse_time(value: str, tz: ZoneInfo, *, trust_offset: bool) -> tuple[datetime, bool]:
    """Return (aware datetime in tz, is_date_only).

    Wall-clock times get the zone attached here, by zoneinfo, which knows when
    daylight saving starts and ends. A model asked for offsets gets them wrong
    across a DST boundary (llm-service/eval/README.md), so for LLM output any
    offset it adds anyway is discarded: trust_offset=False.
    """
    value = value.strip()
    if _DATE_ONLY.match(value):
        return datetime.combine(date.fromisoformat(value), time(0, 0), tz), True
    parsed = datetime.fromisoformat(value.replace(" ", "T", 1))
    if parsed.tzinfo is None or not trust_offset:
        return parsed.replace(tzinfo=tz), False
    return parsed.astimezone(tz), False


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# Shorter than this is one long day or an overnight event, not a multi-day one.
MULTI_DAY_MIN = timedelta(hours=20)


def is_multi_day(start: datetime, end: datetime | None) -> bool:
    """True when the event's last day is after its first day and it runs at least 20 hours.

    An end at exactly midnight is exclusive, the iCalendar convention the Gazette uses
    for all-day events: Oct 13 00:00 to Oct 17 00:00 is Oct 13-16, and Oct 15 00:00
    to Oct 16 00:00 is one day. frontend/src/format.js applies the same rule.
    """
    if end is None or end - start < MULTI_DAY_MIN:
        return False
    last = end - timedelta(microseconds=1) if end.timetz().replace(tzinfo=None) == time(0, 0) else end
    return last.date() > start.date()


# -- urls -----------------------------------------------------------------

_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_cid$|mc_eid$)")


def canonical_url(url: str | None) -> str | None:
    """Lowercase scheme/host, no fragment, no tracking params, no trailing slash."""
    if not url:
        return None
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not _TRACKING.match(k)])
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))


def http_url(url: str | None) -> str | None:
    """The URL unchanged if it is an absolute http(s) URL, else None. Used for output fields."""
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or " " in url:
        return None
    return url


# -- ids ------------------------------------------------------------------

# Toy examples, one per rule below:
#   1. Localist event instance 123                -> "localist-123"
#   2. https://Careers.example.edu/events/resume/?utm_source=x on Oct 22
#                                                 -> "https://careers.example.edu/events/resume@2026-10-22"
#   3. no ID and no link                          -> "h-77c2a934..." (hash of time|place|title)
# The same event always gets the same ID, so the next run's post updates its row.
def make_external_id(c: Candidate, start_local: datetime, tz: ZoneInfo) -> str:
    """Stable id of the event within its source; (source_id, external_id) is the upsert key.

    1. The source's own id when it has one (Localist instance ids).
    2. The event's URL plus its local start date. The date is there because
       recurring events often share one URL (a weekly series lists every
       Thursday under the same link); a time change within the same day
       still updates the same row.
    3. Otherwise a hash of start time, location, and title. Title is included
       because pages without per-event links often list several online events
       at the same time with no location.
    """
    if c.external_id:
        return c.external_id
    url = canonical_url(c.url)
    if url:
        return f"{url}@{start_local.date().isoformat()}"
    basis = "|".join([
        iso(start_local),
        (c.location_name or "").lower(),
        re.sub(r"\W+", " ", c.title.lower()).strip(),
    ])
    return "h-" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:20]


# -- category (tags are in tags.py) -----------------------------------------

CATEGORIES = ("career", "social", "academic", "other")

_KEYWORDS = {
    "career": r"career|recruit|internship|resume|résumé|cover letter|job|employer|hiring|"
              r"info(rmation)? session|networking|interview|fellowship|coffee chat|industry|"
              r"professional development|alumni panel|career fair|mock interview|linkedin",
    "academic": r"lecture|seminar|colloqui|symposium|conference|talk|workshop|research|"
                r"defense|thesis|dissertation|panel|book|reading group|class|course|"
                r"office hours|keynote|speaker|discussion|forum|webinar",
    "social": r"party|mixer|social|reception|happy hour|food|lunch|dinner|breakfast|brunch|"
              r"concert|performance|film|screening|festival|celebration|game|trivia|"
              r"exhibit|tour|open house|music|dance|art|yoga|run|sport|community|meetup",
}
_KEYWORD_RE = {cat: re.compile(rf"\b({pattern})", re.I) for cat, pattern in _KEYWORDS.items()}


# Weighted keyword vote. Source labels count 3x, the title 2x, the description 0.5x.
# Toy example: title "Resume Workshop" gives career 2.0 ("resume") and academic 2.0
# ("workshop"), a tie; "Bring your resume" in the description adds career 0.5 -> career.
def guess_category(texts: list[tuple[float, str]], default: str | None) -> str:
    """Score keyword hits; source labels (hints) and the title count, the description less."""
    scores = {cat: 0.0 for cat in _KEYWORD_RE}
    for weight, text in texts:
        for cat, regex in _KEYWORD_RE.items():
            scores[cat] += weight * len(regex.findall(text or ""))
    best = max(scores, key=scores.get)
    if scores[best] > 0:
        return best
    return default or "other"


# -- the whole record -------------------------------------------------------

def to_event(c: Candidate, *, source_id: str, listing_url: str, tz: ZoneInfo,
             default_category: str | None, extracted_at: str) -> dict:
    """Build the event.schema.json record. Raises ValueError if a time is unreadable."""
    # Feeds' own offsets are trusted; the model's are not (see parse_time).
    trust = c.method != "llm"
    start, start_is_date = parse_time(c.start, tz, trust_offset=trust)
    end = None
    if c.end:
        end, end_is_date = parse_time(c.end, tz, trust_offset=trust)
        if end_is_date:
            # A bare end date means "through that day"; never invent a time of day.
            end = None
            if not start_is_date:
                c.warnings.append(f"end given as a bare date ({c.end}); end_time dropped")
    all_day = c.all_day or start_is_date
    if end is not None and end < start:
        c.warnings.append(f"end {iso(end)} is before start {iso(start)}; end_time dropped")
        end = None

    title = clean_text(c.title, single_line=True) or ""
    description = clean_text(c.description)
    category = c.category if c.category in CATEGORIES else guess_category(
        [(3.0, " ".join(c.hints)), (2.0, title), (0.5, (description or "")[:1500])],
        default_category,
    )

    tags = tag_event(title=title, description=description, labels=[clean_text(h) or "" for h in c.hints],
                     existing=[clean_text(t, single_line=True) or "" for t in c.tags]
                     + (["all-day"] if all_day else [])
                     + (["multi-day"] if is_multi_day(start, end) else []))

    location = None
    if any(v not in (None, "") for v in (c.location_name, c.location_address, c.lat, c.lng)):
        location = {
            "name": clean_text(c.location_name, single_line=True),
            "address": clean_text(c.location_address, single_line=True),
            "lat": c.lat,
            "lng": c.lng,
        }

    # Confidence: how much we trust the method (Localist 0.98 ... LLM 0.75), minus 0.1
    # for every warning raised while cleaning this record (e.g. a link was dropped).
    confidence = max(0.1, BASE_CONFIDENCE.get(c.method, 0.5) - WARNING_PENALTY * len(c.warnings))
    record = {
        "source_id": source_id,
        "external_id": make_external_id(c, start, tz),
        "source_url": http_url(c.url) or listing_url,
        "title": title,
        "description": description,
        "category": category,
        "start_time": iso(start),
        "end_time": iso(end) if end else None,
        "location": location,
        "image_url": http_url(c.image_url),
        "rsvp_url": http_url(c.rsvp_url),
        "tags": tags,
        "extracted_at": extracted_at,
        "confidence": round(confidence, 2),
    }
    # Absent optional fields are left out rather than sent as null: event.schema.json
    # does not allow null for some of them (description).
    return {k: v for k, v in record.items() if v is not None}
