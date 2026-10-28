"""An event's own page, for the description and place its listing or feed left out.

A listing read through the model shows a line or two per event and often no place
(HKS gives no venue at all, Career Services no description for most events). Some
feeds leave the description or venue empty too (the Gazette's Trumba entries,
LibCal), but every one of these links to the event's own page, which has them.
So for those events the pipeline reads that page:

    1. schema.org Event markup on it (jsonld.py), when it describes this event;
    2. otherwise one small model call for just the description and place
       (llm.extract_details), each checked against the page text like any model
       output: a value whose words are not on the page is dropped;
    3. the page's meta description, for a description still missing (in stub
       mode, where no model is called, or when the model found none).

Which events: every event read through the model that has its own page (the
listing's text is a summary; the page's is the organizer's), and any other event
missing its description, or its place while it is not online. Only events inside
the run's window are looked up.

What a page gave is cached by URL (Cache.load_details): reused without fetching
for DETAIL_MAX_AGE_HOURS, and without a model call while the page text is
unchanged. A page that fails costs only those extra fields; the event is posted
as it was. At most MAX_DETAIL_PAGES pages per target and run.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

import config
from fetch import FetchError
from normalize import Candidate, canonical_url, clean_text, http_url
from parsers import jsonld, llm
from validate import title_on_page

log = logging.getLogger("extractor")

# ----------------------------------------------------------------------------
# In plain words: reading each event's own page
#
#     listing says:  "Resume Workshop - Oct 22, 4 PM"   (no description, no room)
#     event page:    full description, "Smith Campus Center 350"
#                  -> 1. schema.org markup on the page?  use it
#                  -> 2. else one small model call (description, venue, address),
#                        each value kept only if its words are on the page
#                  -> 3. still no description? the page's <meta description>
#
# Answers are cached by URL for 72 hours, and a failed page only costs those extra
# fields: the event is still posted with what the listing gave.
# ----------------------------------------------------------------------------
# Detail pages are one event; their text is short. Cut long ones well below a listing's limit.
DETAIL_MAX_CHARS = 30000
_ONLINE = re.compile(r"\b(online|virtual|zoom|webinar|livestream|live stream|teams)\b", re.I)


@dataclass
class DetailStats:
    read: int = 0          # pages fetched
    reused: int = 0        # cached answers used without fetching
    failed: int = 0
    descriptions: int = 0  # events whose description was added or replaced by a fuller one
    places: int = 0        # events that got a place or an address


# Every LLM-read event (a listing line is only a summary), plus any feed event
# missing its description, or missing its place while not online.
def wants_details(c: Candidate) -> bool:
    """Whether this event's own page could add something."""
    if c.method == "llm":
        return True
    no_place = not c.location_name and "virtual" not in c.tags
    return not c.description or no_place


def enrich(found: list[tuple[Candidate, llm.PreparedPage | None]], *, t, ctx, result) -> DetailStats:
    """Fill each candidate's description and place from its own page, in place."""
    stats = DetailStats()
    listing = canonical_url(t.url)
    today = ctx.now.date()
    first = (today - timedelta(days=config.PAST_DAYS)).isoformat()
    last = (today + timedelta(days=config.LOOKAHEAD_DAYS)).isoformat()
    done: dict[str, dict | None] = {}   # one read per page, however many dates it has

    for c, page in found:
        url = http_url(c.url)
        if not url or not wants_details(c) or not (first <= (c.start or "")[:10] <= last):
            continue
        key = canonical_url(url)
        if key == listing or (page is not None and key == canonical_url(page.url)):
            continue
        # A model-read link counts only if it is really on the listing (validate.py would drop it).
        if page is not None and key not in {canonical_url(u) for u in page.urls}:
            continue
        if key not in done:
            if stats.read >= config.MAX_DETAIL_PAGES:
                break
            done[key] = _details_for(url, c.title, t=t, ctx=ctx, result=result, stats=stats)
        if done[key]:
            _apply(c, done[key], stats)
    return stats


def _details_for(url: str, title: str, *, t, ctx, result, stats: DetailStats) -> dict | None:
    saved = ctx.cache.load_details(t.source_id, url)
    fresh = saved and _age_hours(saved.get("read_at")) < config.DETAIL_MAX_AGE_HOURS
    if fresh and not ctx.force:
        stats.reused += 1
        return saved.get("fields")

    try:
        doc = ctx.fetcher.get(t.source_id, url)
    except FetchError as exc:
        log.info("%s: no details from %s: %s", t.source_id, url, exc)
        stats.failed += 1
        return saved.get("fields") if saved else None
    stats.read += 1
    page = llm.prepare(doc.body, doc.url, max_chars=DETAIL_MAX_CHARS)
    if not title_on_page(title, page.text):
        # A page that does not name the event (a script-built calendar, a login wall) has
        # nothing to add, and must not be asked about it.
        return None

    # Event markup first. LibCal's has a description cut short ("...") and no place, so
    # the model is still asked whenever the markup leaves either out.
    fields = _from_jsonld(doc.body, doc.url, title) or {}
    keep = ctx.llm_mode != "stub"   # stub mode asks no model; next run should
    if _complete(fields):
        pass
    elif saved and saved.get("fingerprint") == page.fingerprint and not ctx.force:
        fields = _merge(fields, saved.get("fields") or {})
    elif ctx.llm_mode != "stub":
        try:
            answer, usage = llm.extract_details(page, title=title, client=ctx.http)
        except llm.LLMError as exc:
            log.info("%s: details model call failed for %s: %s", t.source_id, url, exc)
            stats.failed += 1
            answer, keep = {}, False
        else:
            result.prompt_tokens += usage.prompt_tokens
            result.completion_tokens += usage.completion_tokens
        fields = _merge(fields, _grounded(answer, page.text))
    if not fields.get("description"):
        fields["description"] = _meta_description(doc.body)
    if keep:
        ctx.cache.save_details(t.source_id, url, {
            "fields": fields, "fingerprint": page.fingerprint,
            "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
    return fields


def _truncated(text: str | None) -> bool:
    return bool(text) and text.rstrip().endswith(("...", "…"))


def _complete(fields: dict) -> bool:
    """Whether the markup alone gave a whole description and a place."""
    return bool(fields.get("description")) and not _truncated(fields["description"]) \
        and bool(fields.get("location_name"))


def _merge(first: dict, second: dict) -> dict:
    """`first`, with gaps filled from `second`; the longer description, unless it is cut short."""
    out = dict(first)
    for key, value in second.items():
        if not value:
            continue
        if key == "description" and out.get(key):
            if _truncated(out[key]) or (len(value) > len(out[key]) and not _truncated(value)):
                out[key] = value
        elif not out.get(key):
            out[key] = value
    return out


def _grounded(answer: dict, page_text: str) -> dict:
    """The model's fields whose words are on the page; the rest are dropped."""
    out = {}
    for key in ("description", "location_name", "location_address"):
        value = clean_text(answer.get(key)) if answer.get(key) else None
        if not value:
            continue
        if key == "location_name" and value.lower() == "online":
            if _ONLINE.search(page_text):
                out[key] = "Online"
        elif title_on_page(value, page_text):
            out[key] = value
        else:
            log.info("details: dropped %s not found on the page: %r", key, value[:80])
    return out


def _from_jsonld(html: str, url: str, title: str) -> dict | None:
    """Description and place from the page's own Event markup, if it describes this event."""
    for c in jsonld.parse(html, url):
        if title_on_page(c.title, title) or title_on_page(title, c.title):
            fields = {"description": c.description, "location_name": c.location_name,
                      "location_address": c.location_address}
            return {k: v for k, v in fields.items() if v} or None
    return None


def _meta_description(html: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        text = clean_text(tag.get("content")) if tag else None
        if text and len(text) >= 40:
            return text
    return None


def _apply(c: Candidate, fields: dict, stats: DetailStats) -> None:
    description = fields.get("description")
    if description and (not c.description or (len(description) > len(c.description) and not _truncated(description))):
        c.description = description
        stats.descriptions += 1
    name, address = fields.get("location_name"), fields.get("location_address")
    if name == "Online":
        if "virtual" not in c.tags and "hybrid" not in c.tags:
            c.tags.append("virtual")
        if not c.location_name:
            c.location_name = "Online"
            stats.places += 1
        return
    added = False
    if name and not c.location_name:
        c.location_name, added = name, True
    # An address only for the venue the page names, not for a different one the listing gave.
    same_place = not c.location_name or not name or title_on_page(name, c.location_name) \
        or title_on_page(c.location_name, name)
    if address and not c.location_address and same_place:
        c.location_address, added = address, True
    stats.places += added


def _age_hours(stamp: str | None) -> float:
    try:
        then = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return float("inf")
    return (datetime.now(timezone.utc) - then).total_seconds() / 3600
