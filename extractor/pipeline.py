"""One target, start to finish: fetch, parse, validate, post.

    target --fetch--> document(s) --parse--> candidates --details--> --check--> records --dedupe--> unique --post--> backend
                                     |
          feed APIs (localist, trumba, tribe, ics) | jsonld (markup) | llm (text -> llm-service)

Parse method per target (targets.json "parse"):
    localist  Localist calendar JSON API (SEAS, HBS, MIT)
    trumba    Trumba JSON feed (Harvard Gazette central calendar)
    tribe     WordPress "The Events Calendar" REST API (no active source; see SOURCES.md)
    ics       an iCalendar feed (Harvard Library's LibCal)
    jsonld    schema.org Event markup in the page
    llm       cleaned page text through llm-service, following the listing's next
              page (parsers/paging.py) up to MAX_LISTING_PAGES
    auto      jsonld if the page has Event markup, otherwise llm

details.py then reads each event's own page for a description or place the
listing or feed left out.

Failures are per target: the error is recorded, the target goes into the run's
failed.json, and the run moves on. Nothing is retried.
"""
from __future__ import annotations

import logging
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

import httpx

import config
import details
from cache import Cache
from dedupe import CrossSourceIndex, collapse_series
from fetch import Fetcher, FetchError
from ingest import IngestError, post_events
from normalize import Candidate
from parsers import ics, jsonld, llm, localist, paging, tribe, trumba
from report import RunReport, TargetResult
from targets import Target
from validate import Checker

log = logging.getLogger("extractor")


# ----------------------------------------------------------------------------
# In plain words: the run's toolbox
#
# Context bundles everything a step might need (the fetcher, the cache, the
# checker, the report, the clock, the flags). It is passed to every step, so no
# step reaches for global state. `llm_mode` asks llm-service once per run whether
# it is talking to the real model ("proxy") or making things up ("stub").
# ----------------------------------------------------------------------------
@dataclass
class Context:
    fetcher: Fetcher
    http: httpx.Client          # for llm-service and the backend
    cache: Cache
    checker: Checker
    report: RunReport
    event_schema: dict
    now: datetime
    extracted_at: str
    dry_run: bool = False
    force: bool = False
    cross_source: CrossSourceIndex = field(default_factory=CrossSourceIndex)
    _llm_mode: str | None = None
    _llm_mode_known: bool = False

    @property
    def llm_mode(self) -> str | None:
        if not self._llm_mode_known:
            self._llm_mode = llm.gateway_mode(self.http)
            self._llm_mode_known = True
            log.info("llm-service at %s is in %s mode", config.LLM_BASE_URL, self._llm_mode or "unknown")
        return self._llm_mode


# The safety net around one target: whatever goes wrong inside _run() is written
# into the report (and the target into failed.json), and the run moves on.
def run_target(t: Target, ctx: Context) -> TargetResult:
    result = TargetResult(t.source_id, t.url)
    ctx.report.results.append(result)
    try:
        _run(t, ctx, result)
    except (FetchError, llm.LLMError, IngestError) as exc:
        ctx.report.fail(t, result, str(exc))
    except Exception as exc:  # one broken target must not end the run
        log.error("unexpected error on %s:\n%s", t.source_id, traceback.format_exc())
        ctx.report.fail(t, result, f"unexpected {type(exc).__name__}: {exc}")
    log.info("%s: %s %s", t.source_id, result.status, result.detail)
    return result


# ----------------------------------------------------------------------------
# In plain words: one target, start to finish
#
#     1. FETCH + PARSE   get raw events ("candidates") by the cheapest exact route:
#                          a feed/API parser, JSON-LD markup in the page, or the LLM
#     2. DETAILS         open each event's own page to fill a missing description/place
#     3. CHECK           normalize each candidate into a schema record and accept/reject it
#     4. DEDUPE          fold repeats (a weekly series, the same event from two sites)
#     5. POST            send what is left to the backend's ingest endpoint
#
# Toy example, Career Services (an LLM source):
#     every listing page (~17) -> 158 candidates -> details fill descriptions
#     -> 0 rejected -> 23 merged as repeats -> 135 posted (Oct 19 run)
# ----------------------------------------------------------------------------
def _run(t: Target, ctx: Context, result: TargetResult) -> None:
    notes: list[str] = []
    # Each candidate with the page it came from: model output is checked against the
    # text of its own page (validate.py). None for structured methods.
    found: list[tuple[Candidate, llm.PreparedPage | None]]

    # Step 1, route A: the target names a feed/API parser (localist, trumba, tribe, ics).
    if t.parse in FEEDS:
        result.method = t.parse
        found = [(c, None) for c in FEEDS[t.parse](t, ctx)]
    else:
        # Route B/C: fetch the page, look for schema.org Event markup (JSON-LD) first,
        # and only fall back to the LLM when the page has none.
        doc = ctx.fetcher.get(t.source_id, t.url, method=t.fetch)
        candidates = jsonld.parse(doc.body, doc.url) if t.parse in ("auto", "jsonld") else []
        if t.parse == "jsonld" or (t.parse == "auto" and candidates):
            result.method = "jsonld"
            found = [(c, None) for c in candidates]
            if t.parse == "auto" and localist.looks_like_localist(doc.body):
                notes.append("Localist site: parse=localist would read every page of events")
        else:
            result.method = "llm"
            found = _llm_pages(t, ctx, doc, result, notes)
            if found is None:
                return

    # Step 2 (details.py): each event's own page, for the description and place the
    # listing or feed left out. Changes the candidates in place.
    stats = details.enrich(found, t=t, ctx=ctx, result=result)
    if stats.read or stats.reused:
        notes.append(f"details: {stats.read} event pages read, {stats.reused} reused; "
                     f"{stats.descriptions} descriptions, {stats.places} places added"
                     + (f"; {stats.failed} failed" if stats.failed else ""))

    candidates = [c for c, _ in found]
    result.candidates = len(candidates)
    # Step 3: every candidate gets a Verdict (accepted + record, or rejected + reason).
    # `page` is passed for LLM candidates so their title and links can be checked
    # against the text the model actually read.
    verdicts = [
        ctx.checker.check(c, source_id=t.source_id, listing_url=t.url, tz=t.tz,
                          default_category=t.category, extracted_at=ctx.extracted_at, page=page)
        for c, page in found
    ]
    accepted = [v.record for v in verdicts if v.accepted]
    result.rejected = len(verdicts) - len(accepted)
    # Step 4: two dedupe passes. First within this source (recurring series),
    # then against everything earlier sources in this run already posted.
    accepted, repeats = collapse_series(accepted)
    accepted, copies = ctx.cross_source.filter(accepted)
    ctx.report.record(t, verdicts, accepted, repeats + copies)
    result.accepted = len(accepted)
    result.merged = len(repeats) + len(copies)
    if not candidates:
        notes.append("no events found on the page")

    # Step 5: post (unless --dry-run). The backend upserts on (source_id, external_id),
    # so re-posting an event updates its row instead of adding a second one.
    if ctx.dry_run:
        result.status = "dry-run"
    else:
        if accepted:
            totals = post_events(accepted, ctx.http)
            result.inserted, result.updated = totals["inserted"], totals["updated"]
        ctx.cache.record_success(t.source_id, t.url, method=result.method, accepted=result.accepted)
        result.status = "ok"
    result.detail = "; ".join(notes)


# Lookup table: parse method -> "fetch and parse this target". Each entry returns a
# list of Candidates. Adding a new platform = one parser module + one line here.
FEEDS = {
    "localist": lambda t, ctx: localist.parse(localist.fetch_pages(t.source_id, t.url, ctx.fetcher), ctx.now),
    "trumba": lambda t, ctx: trumba.parse(trumba.fetch(t.source_id, t.url, ctx.fetcher, ctx.now)),
    "tribe": lambda t, ctx: tribe.parse(tribe.fetch_pages(t.source_id, t.url, ctx.fetcher, ctx.now)),
    "ics": lambda t, ctx: ics.parse(ctx.fetcher.get(t.source_id, t.url, method=t.fetch, expect="ics")),
}


def _llm_pages(t: Target, ctx: Context, doc, result: TargetResult,
               notes: list[str]) -> list[tuple[Candidate, llm.PreparedPage]] | None:
    """Every page of an LLM listing: extract, then follow its next page.

    Stops at the last page, at a page whose events all start after the lookahead
    window (listings run soonest first), at an empty page, or after MAX_LISTING_PAGES.
    A failure on a later page keeps what the earlier pages found; one on the first
    page fails the target. None means the target was skipped (stub mode).
    """
    # Toy example of the loop below (Career Services):
    #   /events/ -> /events/page/2/ -> ... -> /events/page/17/ (no "next" link) -> stop
    # Each page is cleaned, then either reused from the cache (same text as last run)
    # or sent to the model once. Stop early if a page's events are all past the
    # lookahead window (listings are soonest first), or after MAX_LISTING_PAGES.
    found: list[tuple[Candidate, llm.PreparedPage]] = []
    horizon = (ctx.now + timedelta(days=config.LOOKAHEAD_DAYS)).date().isoformat()
    seen_urls: set[str] = set()
    seen_text: set[str] = set()
    reused = read = 0
    stop = None
    for number in range(1, config.MAX_LISTING_PAGES + 1):
        page = llm.prepare(doc.body, doc.url)
        if page.truncated:
            notes.append(f"page {number} text cut to {config.LLM_MAX_CHARS} characters")
        # A pager can link back to a page we have (?page=1 is often page one again):
        # skip its text but still follow its next link.
        # Some pagers link back to page one under another URL (?page=1). Same text,
        # same fingerprint: skip it so the model is not paid twice for one page.
        if page.fingerprint not in seen_text:
            seen_text.add(page.fingerprint)
            try:
                got = _llm_candidates(t, ctx, page, result)
            except llm.LLMError as exc:
                if number == 1:
                    raise
                stop = f"stopped at page {number}: {exc}"
                break
            if got is None:
                return None
            candidates, from_cache = got
            read += 1
            reused += from_cache
            found += [(c, page) for c in candidates]
            if not candidates and number > 1:
                break
            if candidates and all((c.start or "")[:10] > horizon for c in candidates):
                break
        seen_urls.add(doc.url)
        nxt = paging.next_page_url(doc.body, doc.url)
        if not nxt or nxt in seen_urls:
            break
        try:
            doc = ctx.fetcher.get(t.source_id, nxt, method=t.fetch)
        except FetchError as exc:
            stop = f"stopped at page {number + 1}: {exc}"
            break
    else:
        stop = f"stopped after MAX_LISTING_PAGES={config.MAX_LISTING_PAGES} pages; later pages not read"

    if read > 1:
        notes.append(f"{read} pages")
    if reused:
        notes.append("page unchanged: reused last extraction, no LLM call" if read == 1
                     else f"{reused} of {read} pages unchanged: reused, no LLM call")
    if stop:
        notes.append(stop)
    return found


def _llm_candidates(t: Target, ctx: Context, page: llm.PreparedPage,
                    result: TargetResult) -> tuple[list[Candidate], bool] | None:
    """One page's candidates and whether they came from the cache. The last extraction
    is reused if the page text is unchanged; otherwise the model is called once."""
    # Cheapest first: if this page's cleaned text is byte-for-byte what we sent last
    # time (same fingerprint), reuse that answer. No model call, events still posted.
    if not ctx.force:
        saved = ctx.cache.load_extraction(t.source_id, page.url, page.fingerprint)
        if saved is not None:
            return [Candidate(**c) for c in saved], True

    # Without a Gemini key the gateway answers with placeholder values. Those would be
    # invented events, so the whole target is skipped rather than polluting the feed.
    if ctx.llm_mode == "stub" and not config.LLM_ALLOW_STUB:
        result.status = "skipped"
        result.detail = ("llm-service is in stub mode and would invent events; set UPSTREAM_* on "
                         "llm-service for the real model (or LLM_ALLOW_STUB=true to test plumbing)")
        return None

    answer = llm.extract(page, timezone=t.timezone, today=ctx.now.astimezone(t.tz),
                         event_schema=ctx.event_schema, client=ctx.http)
    result.prompt_tokens += answer.prompt_tokens
    result.completion_tokens += answer.completion_tokens
    if answer.gateway_retries:
        log.info("%s: gateway retried %dx on %s", t.source_id, answer.gateway_retries, page.url)
    # Saved before validation and posting: the model call is the expensive part, and
    # a backend outage should not cost a second one.
    if ctx.llm_mode != "stub":
        ctx.cache.save_extraction(t.source_id, page.url, page.fingerprint,
                                  [asdict(c) for c in answer.candidates])
    return answer.candidates, False
