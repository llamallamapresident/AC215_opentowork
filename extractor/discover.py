"""Propose targets for new sites (--discover) and fixes for broken ones (--heal).

Automates the "Adding a source" steps in SOURCES.md. Nothing it produces goes
into contracts/fixtures/targets.json: every proposal is written to
PENDING_DIR/<source_id>.json for a person to review, then copy in by hand.

    python main.py --discover https://gsas.harvard.edu/calendar [--source-id harvard_gsas]
    python main.py --heal harvard_hks

One proposal, start to finish:

    url --sniff--> parse method + feed URL --profile--> name, category, timezone --trial--> sample events
         (code: platform markers,              (one model call: is this an
          each confirmed by one request)        event listing at all?)

1. Sniff, in code. The methods SOURCES.md prefers, in its order: a platform API
   (localist, trumba, tribe), an iCalendar feed, schema.org Event markup, and
   only then the LLM. A platform is chosen only when one request to its API
   or feed actually answers like one; markers alone are not enough (HSPH has
   Tribe markers and a 403 API).
2. Profile, with one model call on the first DISCOVER_MAX_CHARS of the page's
   cleaned text: whether it lists events at all, the organization's name, a
   default category and the time zone. The model never picks the parse
   method. In stub mode the call is skipped (stub answers are invented) and
   the name comes from the page's <title>.
3. Trial: the proposed target runs through the real pipeline as a dry run,
   capped at TRIAL_LISTING_PAGES listing pages and TRIAL_DETAIL_PAGES event
   pages, so the reviewer sees the events it would produce and why any were
   rejected. --heal also runs the current target the same way, for comparison.

--heal is on demand. A normal run only flags a source whose numbers look wrong
(history.py); healing re-sniffs and re-profiles its URL and proposes the
changed fields, keeping what a person set (name, category, timezone) unless
it is missing.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

import config
import history
import review
from cache import Cache
from fetch import Document, Fetcher, FetchError
from parsers import jsonld, llm, localist, tribe, trumba
from pipeline import Context, run_target
from report import RunReport, git_commit
from targets import Target, validate_items
from validate import Checker

log = logging.getLogger("extractor")

CATEGORIES = ("career", "social", "academic", "other")


# -- 1. sniff: which parse method, in code ----------------------------------------

@dataclass
class Detection:
    parse: str                  # a target.schema.json parse value
    url: str                    # what the target should point at (feed URL, site root, the page)
    fetch: str = "httpx"
    evidence: list[str] = field(default_factory=list)


_TRUMBA_NAME = [
    re.compile(r"webName\s*:\s*[\"']([\w.\-]+)[\"']"),
    re.compile(r"trumba\.com/calendars/([\w\-]+)(?:\.\w+)?"),
]
_ICS_LINK = re.compile(r"\.ics(\?|$)|^webcal:|ical_subscribe|[/?&=]ical(\b|$)|/ical/|format=ical", re.I)
_TRIBE_MARKERS = ("tribe-events", "/wp-json/tribe/")


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/", "", ""))


def _json(doc: Document):
    try:
        return json.loads(doc.body)
    except json.JSONDecodeError:
        return None


def _try(evidence: list[str], what: str, probe) -> bool:
    """Run one confirming request; note the outcome either way."""
    try:
        ok = probe()
    except FetchError as exc:
        evidence.append(f"{what}: no ({exc})")
        return False
    evidence.append(f"{what}: {'yes' if ok else 'no (did not answer like one)'}")
    return bool(ok)


def _is_localist(url: str, source_id: str, fetcher: Fetcher) -> bool:
    payload = _json(fetcher.get(source_id, localist.api_url(url, 1, 7), expect="json"))
    return isinstance(payload, dict) and "events" in payload


def _is_tribe(url: str, source_id: str, fetcher: Fetcher, now: datetime) -> bool:
    payload = _json(fetcher.get(source_id, tribe.api_url(url, now), expect="json"))
    return isinstance(payload, dict) and "events" in payload


def _is_trumba(feed: str, source_id: str, fetcher: Fetcher, now: datetime) -> bool:
    return isinstance(_json(fetcher.get(source_id, trumba.feed_url(feed, now), expect="json")), list)


def _is_ics(url: str, source_id: str, fetcher: Fetcher) -> bool:
    body = fetcher.get(source_id, url, expect="ics").body
    return "BEGIN:VCALENDAR" in body and "BEGIN:VEVENT" in body


def _ics_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    found: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if _ICS_LINK.search(href):
            href = "https:" + href[len("webcal:"):] if href.lower().startswith("webcal:") else href
            href = urljoin(base_url, href)
            if href not in found:
                found.append(href)
    return found


def sniff(url: str, source_id: str, fetcher: Fetcher, now: datetime) -> tuple[Detection, Document | None]:
    """The best parse method for url, and the page itself when it was fetched.

    Raises FetchError when the page cannot be fetched at all."""
    evidence: list[str] = []
    if url.lower().startswith("webcal:"):
        url = "https:" + url[len("webcal:"):]
    parts = urlsplit(url)

    # The URL alone can name a feed: what a fix sees for an existing feed target.
    if parts.netloc.endswith("trumba.com") and "/calendars/" in parts.path:
        if _try(evidence, "Trumba feed URL", lambda: _is_trumba(url, source_id, fetcher, now)):
            return Detection("trumba", url, evidence=evidence), None
    if parts.path.rstrip("/").endswith(localist.API_PATH):
        if _try(evidence, "Localist API URL", lambda: _is_localist(url, source_id, fetcher)):
            return Detection("localist", url, evidence=evidence), None
    if tribe.API_PATH in parts.path:
        if _try(evidence, "Tribe API URL", lambda: _is_tribe(url, source_id, fetcher, now)):
            return Detection("tribe", url, evidence=evidence), None
    if _ICS_LINK.search(url):
        if _try(evidence, "iCalendar feed URL", lambda: _is_ics(url, source_id, fetcher)):
            return Detection("ics", url, evidence=evidence), None

    doc = fetcher.get(source_id, url)
    html = doc.body

    if localist.looks_like_localist(html):
        root = _origin(doc.url)
        if _try(evidence, f"Localist markers; API at {root}", lambda: _is_localist(root, source_id, fetcher)):
            return Detection("localist", root, evidence=evidence), doc

    # A page can embed several Trumba calendars (the Gazette has a sidebar of ongoing
    # events); the main one is the name the page refers to most.
    names = Counter(m.group(1) for pattern in _TRUMBA_NAME for m in pattern.finditer(html))
    for name, _ in names.most_common(3):
        feed = f"https://www.trumba.com/calendars/{name}.json"
        if _try(evidence, f"Trumba calendar {name!r}", lambda feed=feed: _is_trumba(feed, source_id, fetcher, now)):
            return Detection("trumba", feed, evidence=evidence), doc

    if any(marker in html for marker in _TRIBE_MARKERS):
        root = _origin(doc.url)
        if _try(evidence, f"Tribe markers; API at {root}", lambda: _is_tribe(root, source_id, fetcher, now)):
            return Detection("tribe", root, evidence=evidence), doc

    for link in _ics_links(html, doc.url)[:3]:
        if _try(evidence, f"iCalendar link {link}", lambda link=link: _is_ics(link, source_id, fetcher)):
            return Detection("ics", link, evidence=evidence), doc

    events = jsonld.parse(html, doc.url)
    if events:
        evidence.append(f"schema.org Event markup: {len(events)} events (first page of the listing only)")
        return Detection("jsonld", url, evidence=evidence), doc

    # A list built in JavaScript: the plain page has few dates, the rendered one many.
    text = llm.prepare(html, doc.url).text
    rendered = _try_rendering(url, source_id, fetcher, text, evidence)
    if rendered is not None:
        events = jsonld.parse(rendered.body, rendered.url)
        if events:
            evidence.append(f"schema.org Event markup once rendered: {len(events)} events")
            return Detection("jsonld", url, fetch="playwright", evidence=evidence), rendered
        evidence.append("no Event markup once rendered: the rendered page goes through the LLM")
        return Detection("llm", url, fetch="playwright", evidence=evidence), rendered

    evidence.append("no platform API, feed, or Event markup: the page goes through the LLM")
    if len(text) < 500:
        evidence.append(f"only {len(text)} characters of text: the list may be built in JavaScript "
                        "(try fetch: playwright)")
    return Detection("llm", url, evidence=evidence), doc


_DATE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b"
    r"|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b"
    r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b20\d\d-\d\d-\d\d\b", re.I)


def date_count(text: str) -> int:
    """How many date-like strings a page's text has: a listing has several."""
    return len(_DATE.findall(text))


def _try_rendering(url: str, source_id: str, fetcher: Fetcher, text: str,
                   evidence: list[str]) -> Document | None:
    """The rendered page, when the plain one looks empty and rendering shows a list.

    Only tried when the plain page has fewer than RENDER_MIN_DATES dates and Playwright
    is installed; kept when rendering adds at least RENDER_MIN_DATES dates."""
    before = date_count(text)
    if before >= config.RENDER_MIN_DATES:
        return None
    if not fetcher.playwright_available():
        evidence.append(f"only {before} dates in the plain page; Playwright is not installed, so "
                        "rendering it in a browser was not tried")
        return None
    try:
        rendered = fetcher.get(source_id, url, method="playwright")
    except FetchError as exc:
        evidence.append(f"only {before} dates in the plain page; rendering it failed: {exc}")
        return None
    after = date_count(llm.prepare(rendered.body, rendered.url).text)
    done = f" ({'; '.join(fetcher.last_actions)})" if fetcher.last_actions else ""
    if after - before >= config.RENDER_MIN_DATES:
        evidence.append(f"the plain page has {before} dates, the page rendered in a browser {after}"
                        f"{done}: fetch: playwright")
        return rendered
    evidence.append(f"rendered in a browser too: {after} dates against {before}, not worth a browser")
    return None


# -- 2. profile: what the site is, from the model ----------------------------------

PROFILE_PROMPT = """You are adding a new source to a campus events app. Read this
page and describe it as a whole.

- is_event_listing: true if the page lists upcoming events (talks, workshops,
  performances, info sessions, ...) with their dates. false for one event's own
  page, a news article, a homepage without dated events, or an error or login page.
- reason: one sentence saying why.
- name: the organization that runs the page, as the page names it
  ("Harvard Kennedy School"); null if it does not say.
- category: "career", "academic" or "social" if most of the events are clearly
  that kind; "mixed" otherwise.
- timezone: the IANA time zone of the venues ("America/New_York" for Boston or
  Cambridge); null if the page gives no clue.
- events_on_page: about how many events this page lists (0 if none).

Page URL: {url}

Page content:
\"\"\"
{text}
\"\"\"
"""

PROFILE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_event_listing": {"type": "boolean"},
        "reason": {"type": "string"},
        "name": {"type": ["string", "null"]},
        "category": {"type": "string", "enum": ["career", "academic", "social", "mixed"]},
        "timezone": {"type": ["string", "null"]},
        "events_on_page": {"type": "integer"},
    },
    "required": ["is_event_listing", "reason", "name", "category", "timezone", "events_on_page"],
    "additionalProperties": False,
}


@dataclass
class Profile:
    used_model: bool
    is_event_listing: bool | None = None
    reason: str | None = None
    name: str | None = None
    category: str | None = None        # a target category, or None to let the extractor guess
    timezone: str | None = None        # a valid IANA zone, or None for the default
    events_on_page: int | None = None
    note: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _page_title(html: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    return title or None


def _valid_zone(value) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        ZoneInfo(value)
    except Exception:
        return None
    return value


def profile(doc: Document | None, *, http: httpx.Client, mode: str | None) -> Profile:
    """One model call about the page, or the page title alone when no call is allowed."""
    if doc is None:
        return Profile(used_model=False, note="a feed URL, no page to read")
    title = _page_title(doc.body)
    if mode == "stub" and not config.LLM_ALLOW_STUB:
        return Profile(used_model=False, name=title,
                       note="llm-service is in stub mode; the page was not checked by a model")
    page = llm.prepare(doc.body, doc.url, max_chars=config.DISCOVER_MAX_CHARS)
    try:
        content, usage, _ = llm._chat([
            {"role": "system", "content": llm.SYSTEM_PROMPT},
            {"role": "user", "content": PROFILE_PROMPT.format(url=doc.url, text=page.text)},
        ], "SourceProfile", PROFILE_SCHEMA, http)
    except llm.LLMError as exc:
        return Profile(used_model=False, name=title, note=f"model call failed: {exc}")
    if not isinstance(content, dict):
        return Profile(used_model=False, name=title, note="model answer was not a JSON object")
    category = content.get("category")
    return Profile(
        used_model=True,
        is_event_listing=bool(content.get("is_event_listing")),
        reason=content.get("reason"),
        name=(content.get("name") or title),
        category=category if category in CATEGORIES else None,
        timezone=_valid_zone(content.get("timezone")),
        events_on_page=content.get("events_on_page"),
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
    )


# -- 3. trial: what the proposed target would produce ------------------------------

@contextmanager
def _capped():
    saved = config.MAX_LISTING_PAGES, config.MAX_DETAIL_PAGES
    config.MAX_LISTING_PAGES, config.MAX_DETAIL_PAGES = config.TRIAL_LISTING_PAGES, config.TRIAL_DETAIL_PAGES
    try:
        yield
    finally:
        config.MAX_LISTING_PAGES, config.MAX_DETAIL_PAGES = saved


def trial(target: Target, *, fetcher: Fetcher, http: httpx.Client, cache: Cache,
          event_schema: dict, now: datetime, mode: str | None, sample: int = 5) -> dict:
    """A capped dry run of one target through the real pipeline. Its report goes under
    CACHE_DIR/trials/, apart from real runs (a heal runs two trials within a second)."""
    root = config.CACHE_DIR / "trials" / f"{target.source_id}-{uuid.uuid4().hex[:8]}"
    report = RunReport(root)
    ctx = Context(fetcher=fetcher, http=http, cache=cache, checker=Checker(event_schema, now),
                  report=report, event_schema=event_schema, now=now,
                  extracted_at=now.isoformat(timespec="seconds"), dry_run=True,
                  _llm_mode=mode, _llm_mode_known=True)
    with _capped():
        result = run_target(target, ctx)
    out = report.write()
    events = json.loads((out / "events.json").read_text(encoding="utf-8"))
    reasons: Counter[str] = Counter()
    rejected = out / "rejected.jsonl"
    if rejected.is_file():
        for line in rejected.read_text(encoding="utf-8").splitlines():
            for reason in json.loads(line).get("reasons") or []:
                reasons[re.sub(r"'[^']*'|\"[^\"]*\"", "…", reason)[:100]] += 1
    return {
        "status": result.status,
        "method": result.method,
        "detail": result.detail,
        "found": result.candidates,
        "accepted": result.accepted,
        "rejected": result.rejected,
        "llm_tokens": result.prompt_tokens + result.completion_tokens,
        "limits": {"listing_pages": config.TRIAL_LISTING_PAGES, "event_pages": config.TRIAL_DETAIL_PAGES},
        "sample": [{k: e.get(k) for k in ("title", "start_time", "location_name", "source_url") if e.get(k)}
                   for e in events[:sample]],
        "rejection_reasons": dict(reasons.most_common(5)),
        "report": str(out),
    }


# -- proposals ---------------------------------------------------------------------

_HOST_NOISE = {"www", "events", "event", "calendar", "calendars", "cal", "edu", "com", "org",
               "net", "gov", "io", "us", "uk"}


def suggest_source_id(url: str) -> str:
    """harvard_seas from events.seas.harvard.edu: the host's meaningful labels, reversed."""
    host = urlsplit(url).hostname or ""
    labels = [re.sub(r"[^a-z0-9]+", "_", label) for label in host.lower().split(".")
              if label and label not in _HOST_NOISE]
    sid = "_".join(reversed(labels)).strip("_") or "source"
    if not sid[0].isalpha():
        sid = "s_" + sid
    return sid


def _existing(targets_path: str | Path) -> list[dict]:
    try:
        items = json.loads(Path(targets_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return items if isinstance(items, list) else []


@dataclass
class Tools:
    """What a proposal needs to fetch, call the model, and run a trial."""
    fetcher: Fetcher
    http: httpx.Client
    cache: Cache
    event_schema: dict
    now: datetime
    mode: str | None
    run_trial: bool = True


def _warnings(prof: Profile, det: Detection, tried: dict | None) -> list[str]:
    out = []
    if prof.used_model and prof.is_event_listing is False:
        out.append(f"the model does not think this page lists events: {prof.reason}")
    if any("JavaScript" in e for e in det.evidence):
        out.append("the page has almost no text; it may need fetch: playwright")
    if tried is not None:
        if tried["status"] == "failed":
            out.append(f"the trial run failed: {tried['detail']}")
        elif tried["status"] == "skipped":
            out.append("the trial run was skipped (llm-service in stub mode); no events were checked")
        elif tried["accepted"] == 0:
            out.append("the trial run accepted no events")
    return out


def discover(url: str, tools: Tools, *, source_id: str | None = None,
             targets_path: str | Path = config.TARGETS_FILE) -> dict:
    """A proposal to add url as a new target."""
    sid = source_id or suggest_source_id(url)
    det, doc = sniff(url, sid, tools.fetcher, tools.now)
    prof = profile(doc, http=tools.http, mode=tools.mode)

    target = {"source_id": sid, "url": det.url, "kind": "html", "geo_hint": None,
              "discovered_at": tools.now.isoformat(timespec="seconds").replace("+00:00", "Z")}
    if prof.name:
        target["name"] = prof.name[:120]
    target["fetch"] = det.fetch
    target["parse"] = det.parse
    target["timezone"] = prof.timezone or config.DEFAULT_TIMEZONE
    if prof.category:
        target["category"] = prof.category

    notes = []
    clash = [t for t in _existing(targets_path) if t.get("source_id") == sid]
    if clash:
        notes.append(f"source_id {sid!r} is already in {targets_path} for {clash[0].get('url')}; "
                     "pass --source-id to choose another, or use --heal to fix that source")

    tried = _trial(target, tools)
    return _proposal("add", target, det, prof, tried, notes=notes)


def heal(current: dict, tools: Tools, *, anomaly: dict | None) -> dict:
    """A proposal to change an existing target, made by re-reading its URL."""
    sid = current["source_id"]
    det, doc = sniff(current["url"], sid, tools.fetcher, tools.now)
    prof = profile(doc, http=tools.http, mode=tools.mode)

    target = dict(current)
    # Compare with the defaults filled in, so an absent "fetch" equals "httpx".
    effective = {"fetch": "httpx", "parse": "auto", "timezone": config.DEFAULT_TIMEZONE, **current}
    for key, value in (("url", det.url), ("parse", det.parse), ("fetch", det.fetch)):
        if key == "parse" and effective["parse"] == "auto" and value in ("jsonld", "llm"):
            continue   # auto already makes this choice on every run
        if effective.get(key) != value:
            target[key] = value
    # What a person set stays; the model only fills what is missing.
    if not target.get("name") and prof.name:
        target["name"] = prof.name[:120]
    if not current.get("timezone") and prof.timezone and prof.timezone != config.DEFAULT_TIMEZONE:
        target["timezone"] = prof.timezone
    if not target.get("category") and prof.category:
        target["category"] = prof.category

    keys = sorted(set(current) | set(target))
    diff = {k: [current.get(k), target.get(k)] for k in keys
            if current.get(k) != target.get(k) and k != "discovered_at"}
    if diff:
        target["discovered_at"] = tools.now.isoformat(timespec="seconds").replace("+00:00", "Z")

    before = _trial(current, tools)
    after = _trial(target, tools) if diff else before
    notes = []
    if not diff:
        notes.append("re-reading the site proposes the same target. If its numbers dropped, the "
                     "change is likely on the site (fewer events, a new layout the model misreads, "
                     "or a block); compare the trial with the run history")
    proposal = _proposal("fix", target, det, prof, after, notes=notes)
    proposal.update({"current": current, "diff": diff, "anomaly": anomaly, "trial_current": before})
    return proposal


def _trial(item: dict, tools: Tools) -> dict | None:
    if not tools.run_trial:
        return None
    return trial(Target(**item), fetcher=tools.fetcher, http=tools.http, cache=tools.cache,
                 event_schema=tools.event_schema, now=tools.now, mode=tools.mode)


def _proposal(action: str, target: dict, det: Detection, prof: Profile, tried: dict | None,
              *, notes: list[str]) -> dict:
    errors = validate_items([target])
    if errors:   # a bug here, not in the site: say so rather than write a target that cannot load
        raise ValueError("proposed target is invalid:\n  " + "\n  ".join(errors))
    return {
        "action": action,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "target": target,
        "detection": asdict(det),
        "profile": asdict(prof),
        "trial": tried,
        "warnings": _warnings(prof, det, tried),
        "notes": notes,
        "review": ("Check the trial's sample events against the site. To accept: put `target` in "
                   "contracts/fixtures/targets.json" + (" in place of the entry with the same source_id"
                   if action == "fix" else "") + ", add or update its row in extractor/SOURCES.md, "
                   "and delete this file: python main.py --accept <source_id> does all three. To reject: "
                   "python main.py --reject <source_id> --reason \"...\"."),
    }


def write_pending(proposal: dict, directory: Path | None = None) -> Path:
    directory = Path(directory or config.PENDING_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{proposal['target']['source_id']}.json"
    if path.exists():
        log.info("replacing the earlier proposal at %s", path)
    with open(path, "w", encoding="utf-8", newline="\n") as f:   # \n also on Windows: committed
        f.write(json.dumps(proposal, indent=2, ensure_ascii=False) + "\n")
    return path


def describe(proposal: dict, path: Path | None) -> str:
    """A short console summary of a proposal (path None: it was not written)."""
    t = proposal["target"]
    lines = [f"{proposal['action']} {t['source_id']}: parse={t['parse']} url={t['url']}"]
    if t.get("name"):
        lines.append(f"  name: {t['name']}  category: {t.get('category', '(guessed per event)')}  "
                     f"timezone: {t.get('timezone')}")
    for key, (old, new) in (proposal.get("diff") or {}).items():
        lines.append(f"  {key}: {old!r} -> {new!r}")
    for e in proposal["detection"]["evidence"]:
        lines.append(f"  - {e}")
    prof = proposal["profile"]
    if prof.get("used_model"):
        lines.append(f"  model: {'an event listing' if prof.get('is_event_listing') else 'NOT an event listing'}"
                     f" ({prof.get('reason')})")
    elif prof.get("note"):
        lines.append(f"  model: not asked ({prof['note']})")
    for label, tried in (("current", proposal.get("trial_current")), ("trial", proposal.get("trial"))):
        if tried and not (label == "current" and tried is proposal.get("trial")):
            lines.append(f"  {label}: {tried['status']} via {tried['method']}, "
                         f"{tried['accepted']} accepted / {tried['rejected']} rejected of {tried['found']}")
    for s in (proposal.get("trial") or {}).get("sample", []):
        lines.append(f"    · {s.get('start_time', '?')[:16]}  {s.get('title')}")
    for w in proposal["warnings"]:
        lines.append(f"  WARNING: {w}")
    for n in proposal["notes"]:
        lines.append(f"  note: {n}")
    if path is not None:
        lines.append(f"proposal written to {path} (review it; nothing was added to targets.json)")
    else:
        lines.append("nothing to propose: no proposal written")
    return "\n".join(lines)


def discover_many(path: str | Path, tools: Tools, *, targets_path: str | Path = config.TARGETS_FILE,
                  limit: int = 20, pending_dir: Path | None = None) -> int:
    """--discover for every target in a file (the crawler's candidates.json).

    Skips a candidate that already has a proposal in pending/, and drops a proposal
    whose detected URL is already a target: the crawler sees pages, and two pages can
    lead to one feed (a department page embedding the Gazette's calendar). Stops after
    `limit` proposals. Returns 0, or 1 if any candidate could not be read."""
    pending = Path(pending_dir or config.PENDING_DIR)
    try:
        candidates = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.error("cannot read candidates from %s: %s", path, exc)
        return 1
    existing = {t.get("url") for t in _existing(targets_path)}
    rejected = {e.get("source_id") for e in review.load_rejected()}
    rejected_hosts = review.rejected_hosts()
    status = written = 0
    for item in candidates:
        if written >= limit:
            log.info("stopped after %d proposals (--max-proposals); %d candidates not read",
                     limit, len(candidates) - candidates.index(item))
            break
        sid, url = item.get("source_id"), item.get("url")
        if not sid or not url:
            continue
        if sid in rejected or review.host(url) in rejected_hosts:
            log.info("%s: rejected before (%s); skipped", sid, config.REJECTED_FILE.name)
            continue
        if (pending / f"{sid}.json").exists():
            log.info("%s: a proposal is already pending; skipped", sid)
            continue
        try:
            proposal = discover(url, tools, source_id=sid, targets_path=targets_path)
        except FetchError as exc:
            log.error("%s: could not read %s: %s", sid, url, exc)
            status = 1
            continue
        if proposal["target"]["url"] in existing:
            log.info("%s: %s is read through %s, already a target; no proposal",
                     sid, url, proposal["target"]["url"])
            continue
        proposal["crawled_url"] = url
        if not proposal["target"].get("name") and item.get("name"):
            proposal["target"]["name"] = item["name"]
        out = write_pending(proposal, pending)
        written += 1
        print("\n" + describe(proposal, out) + "\n")
    log.info("%d proposal(s) written to %s", written, pending)
    return status


def heal_inputs(source_id: str, targets_path: str | Path) -> list[tuple[dict, dict | None]]:
    """Each target with this source_id, with the anomaly its history shows (or None)."""
    current = [t for t in _existing(targets_path) if t.get("source_id") == source_id]
    out = []
    for item in current:
        rows = [r for r in history.load(config.CACHE_DIR, source_id) if r.get("url") == item.get("url")]
        found = history.assess(rows, source_id)
        out.append((item, found.to_json() if found else None))
    return out
