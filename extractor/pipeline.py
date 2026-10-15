"""One target, start to finish: fetch, parse, validate, post.

    target --fetch--> document(s) --parse--> candidates --check--> records --dedupe--> unique --post--> backend
                                     |
          feed APIs (localist, trumba, tribe, ics) | jsonld (markup) | llm (text -> llm-service)

Parse method per target (targets.json "parse"):
    localist  Localist calendar JSON API (SEAS, HBS, MIT)
    trumba    Trumba JSON feed (Harvard Gazette central calendar)
    tribe     WordPress "The Events Calendar" REST API (no active source; see SOURCES.md)
    ics       an iCalendar feed (Harvard Library's LibCal)
    jsonld    schema.org Event markup in the page
    llm       cleaned page text through llm-service
    auto      jsonld if the page has Event markup, otherwise llm

Failures are per target: the error is recorded, the target goes into the run's
failed.json, and the run moves on. Nothing is retried.
"""
from __future__ import annotations

import logging
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime

import httpx

import config
from cache import Cache
from dedupe import CrossSourceIndex, collapse_series
from fetch import Fetcher, FetchError
from ingest import IngestError, post_events
from normalize import Candidate
from parsers import ics, jsonld, llm, localist, tribe, trumba
from report import RunReport, TargetResult
from targets import Target
from validate import Checker

log = logging.getLogger("extractor")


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


def _run(t: Target, ctx: Context, result: TargetResult) -> None:
    page = None
    notes: list[str] = []

    if t.parse in FEEDS:
        result.method = t.parse
        candidates = FEEDS[t.parse](t, ctx)
    else:
        doc = ctx.fetcher.get(t.source_id, t.url, method=t.fetch)
        candidates = jsonld.parse(doc.body, doc.url) if t.parse in ("auto", "jsonld") else []
        if t.parse == "jsonld" or (t.parse == "auto" and candidates):
            result.method = "jsonld"
            if t.parse == "auto" and localist.looks_like_localist(doc.body):
                notes.append("Localist site: parse=localist would read every page of events")
        else:
            result.method = "llm"
            page = llm.prepare(doc.body, doc.url)
            if page.truncated:
                notes.append(f"page text cut to {config.LLM_MAX_CHARS} characters")
            candidates = _llm_candidates(t, ctx, page, result, notes)
            if candidates is None:
                return

    result.candidates = len(candidates)
    verdicts = [
        ctx.checker.check(c, source_id=t.source_id, listing_url=t.url, tz=t.tz,
                          default_category=t.category, extracted_at=ctx.extracted_at, page=page)
        for c in candidates
    ]
    accepted = [v.record for v in verdicts if v.accepted]
    result.rejected = len(verdicts) - len(accepted)
    accepted, repeats = collapse_series(accepted)
    accepted, copies = ctx.cross_source.filter(accepted)
    ctx.report.record(t, verdicts, accepted, repeats + copies)
    result.accepted = len(accepted)
    result.merged = len(repeats) + len(copies)
    if not candidates:
        notes.append("no events found on the page")

    if ctx.dry_run:
        result.status = "dry-run"
    else:
        if accepted:
            totals = post_events(accepted, ctx.http)
            result.inserted, result.updated = totals["inserted"], totals["updated"]
        ctx.cache.record_success(t.source_id, t.url, method=result.method, accepted=result.accepted)
        result.status = "ok"
    result.detail = "; ".join(notes)


FEEDS = {
    "localist": lambda t, ctx: localist.parse(localist.fetch_pages(t.source_id, t.url, ctx.fetcher), ctx.now),
    "trumba": lambda t, ctx: trumba.parse(trumba.fetch(t.source_id, t.url, ctx.fetcher, ctx.now)),
    "tribe": lambda t, ctx: tribe.parse(tribe.fetch_pages(t.source_id, t.url, ctx.fetcher, ctx.now)),
    "ics": lambda t, ctx: ics.parse(ctx.fetcher.get(t.source_id, t.url, method=t.fetch, expect="ics")),
}


def _llm_candidates(t: Target, ctx: Context, page: llm.PreparedPage, result: TargetResult,
                    notes: list[str]) -> list[Candidate] | None:
    """Reuse the last extraction if the page text is unchanged; otherwise call the model once."""
    if not ctx.force:
        saved = ctx.cache.load_extraction(t.source_id, t.url, page.fingerprint)
        if saved is not None:
            notes.append("page unchanged: reused last extraction, no LLM call")
            return [Candidate(**c) for c in saved]

    if ctx.llm_mode == "stub" and not config.LLM_ALLOW_STUB:
        result.status = "skipped"
        result.detail = ("llm-service is in stub mode and would invent events; set UPSTREAM_* on "
                         "llm-service for the real model (or LLM_ALLOW_STUB=true to test plumbing)")
        return None

    answer = llm.extract(page, timezone=t.timezone, today=ctx.now.astimezone(t.tz),
                         event_schema=ctx.event_schema, client=ctx.http)
    result.prompt_tokens, result.completion_tokens = answer.prompt_tokens, answer.completion_tokens
    if answer.gateway_retries:
        notes.append(f"gateway retried {answer.gateway_retries}x")
    # Saved before validation and posting: the model call is the expensive part, and
    # a backend outage should not cost a second one.
    if ctx.llm_mode != "stub":
        ctx.cache.save_extraction(t.source_id, t.url, page.fingerprint,
                                  [asdict(c) for c in answer.candidates])
    return answer.candidates
