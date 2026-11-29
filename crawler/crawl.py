r"""The crawl: best-first from the seeds, within the allowed domains and the budget.

    seeds --fetch--> page --classify--> listing? --> candidate
                       \--links--> scored --> frontier (most event-like first)

The frontier is a priority queue, so the budget (MAX_PAGES, MAX_PAGES_PER_HOST,
MAX_DEPTH, MAX_SECONDS) is spent on the links most likely to be event pages.
Links are queued only when they look event-like, with one exception: a link to
another allowed host near the seeds ("Graduate School of Design" on the
university's school list) is followed, since that host's events page is linked
from its own homepage.

Hosts already read (targets.json), already proposed (extractor/pending/), or
listed under "ignore" in seeds.json are never proposed, and are not crawled
past their front door.
"""
from __future__ import annotations

import heapq
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import config
from classify import PageInfo, classify, host, in_domains, link_score, links, normalize
from fetch import Fetcher, FetchError

log = logging.getLogger("crawler")


@dataclass
class Seeds:
    domains: list[str]
    urls: list[str]
    ignore_hosts: set[str]

    @classmethod
    def load(cls, path: Path) -> "Seeds":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        urls = []
        for item in data.get("seeds", []):
            raw = item["url"] if isinstance(item, dict) else item
            url = normalize(raw, raw)
            if url:
                urls.append(url)
        ignore = {i["host"].lower() for i in data.get("ignore", []) if isinstance(i, dict) and i.get("host")}
        return cls(domains=[d.lower() for d in data.get("allowed_domains", [])], urls=urls, ignore_hosts=ignore)


@dataclass
class Visit:
    url: str
    depth: int
    status: str                 # listing | page | error
    detail: str = ""
    info: PageInfo | None = None


@dataclass
class CrawlResult:
    visits: list[Visit] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)
    stopped: str = "frontier empty"
    seconds: float = 0.0

    @property
    def listings(self) -> list[PageInfo]:
        return [v.info for v in self.visits if v.status == "listing" and v.info is not None]

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1


def known_hosts(targets_file: Path, pending_dir: Path, rejected_file: Path | None = None) -> set[str]:
    """Hosts the extractor already reads, has a proposal for, or had one rejected."""
    found: set[str] = set()
    try:
        for t in json.loads(Path(targets_file).read_text(encoding="utf-8")):
            found.add(host(t.get("url", "")))
    except (OSError, json.JSONDecodeError):
        pass
    if Path(pending_dir).is_dir():
        for p in Path(pending_dir).glob("*.json"):
            try:
                proposal = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            found.add(host(proposal.get("target", {}).get("url", "")))
            found.add(host(proposal.get("crawled_url", "") or ""))
    if rejected_file:
        try:
            for entry in json.loads(Path(rejected_file).read_text(encoding="utf-8")):
                found.update(entry.get("hosts") or [])
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
    return {h for h in found if h}


def crawl(seeds: Seeds, fetcher: Fetcher, *, skip_hosts: set[str]) -> CrawlResult:
    result = CrawlResult()
    started = time.monotonic()
    frontier: list[tuple[int, int, str, int]] = []
    queued: set[str] = set()
    fetched: set[str] = set()
    per_host: dict[str, int] = {}
    order = 0

    def push(url: str, depth: int, priority: int) -> None:
        nonlocal order
        if url in queued:
            return
        queued.add(url)
        order += 1
        heapq.heappush(frontier, (-priority, order, url, depth))

    for url in seeds.urls:
        if in_domains(url, seeds.domains):
            push(url, 0, 1000)
        else:
            result.skip("seed outside allowed_domains")
            log.info("seed %s is outside allowed_domains; skipped", url)

    def take() -> tuple[tuple | None, float]:
        """The best queued URL whose host may be asked now, else (None, seconds until
        the soonest one may). A host with a long Crawl-delay (30 s on some sites) waits
        its turn while others are read; nothing is fetched sooner than robots.txt allows."""
        deferred, soonest, chosen = [], float("inf"), None
        while frontier and len(deferred) < 500:
            item = heapq.heappop(frontier)
            if per_host.get(host(item[2]), 0) >= config.MAX_PAGES_PER_HOST:
                result.skip("host page budget used")
                continue
            # Read robots.txt first (itself a request to the host), so its Crawl-delay
            # shows up in ready_in() rather than as a sleep inside fetcher.get().
            if not fetcher.allowed(item[2]):
                result.skip("robots.txt disallows")
                continue
            wait = fetcher.ready_in(item[2])
            if wait <= 0:
                chosen = item
                break
            deferred.append(item)
            soonest = min(soonest, wait)
        for item in deferred:
            heapq.heappush(frontier, item)
        return chosen, (0.0 if chosen else soonest)

    while frontier:
        if len(result.visits) >= config.MAX_PAGES:
            result.stopped = f"MAX_PAGES={config.MAX_PAGES}"
            break
        if time.monotonic() - started > config.MAX_SECONDS:
            result.stopped = f"MAX_SECONDS={config.MAX_SECONDS:g}"
            break
        item, wait = take()
        if item is None:
            if wait != float("inf"):
                time.sleep(min(wait, 1.0))
            continue
        _, _, url, depth = item
        h = host(url)
        if per_host.get(h, 0) >= config.MAX_PAGES_PER_HOST:
            result.skip("host page budget used")
            continue
        per_host[h] = per_host.get(h, 0) + 1

        try:
            page = fetcher.get(url)
        except FetchError as exc:
            result.visits.append(Visit(url, depth, "error", str(exc)))
            continue
        final = normalize(page.url, page.url) or url
        if final in fetched:          # a redirect onto a page already read
            result.skip("redirect to a page already read")
            continue
        fetched.update({url, final})
        queued.add(final)
        info = classify(page.html, final)
        status = "listing" if info.is_listing else "page"
        result.visits.append(Visit(final, depth, status, info.why, info))
        log.info("%-7s d%d %s (%s)", status, depth, final, info.why)

        # A known or ignored host is read only at its front door (a seed): enough to
        # find links to other hosts, without crawling a site we already have.
        if depth >= config.MAX_DEPTH or (h in skip_hosts and depth > 0):
            continue
        for link, text in links(page.html, page.url):
            lh = host(link)
            if not in_domains(link, seeds.domains):
                continue
            if lh in seeds.ignore_hosts:
                result.skip("ignored host")
                continue
            if lh in skip_hosts and lh != h:
                result.skip("host already a target or proposal")
                continue
            score = link_score(link, text)
            if lh != h and depth <= 1 and score == 0:
                score = 1                      # explore another school's or center's site
            if score > 0:
                push(link, depth + 1, score * 10 - depth)

    result.seconds = round(time.monotonic() - started, 1)
    return result


# -- candidates --------------------------------------------------------------------

_HOST_NOISE = {"www", "events", "event", "calendar", "calendars", "cal", "edu", "com", "org",
               "net", "gov", "io", "us", "uk"}


def suggest_source_id(url: str) -> str:
    """harvard_seas from events.seas.harvard.edu; the same rule as extractor/discover.py."""
    labels = [re.sub(r"[^a-z0-9]+", "_", label) for label in host(url).split(".")
              if label and label not in _HOST_NOISE]
    sid = "_".join(reversed(labels)).strip("_") or "source"
    return sid if sid[0].isalpha() else "s_" + sid


def select(listings: list[PageInfo], *, skip_hosts: set[str], ignore_hosts: set[str]) -> list[PageInfo]:
    """The best listing per host, best first, leaving out hosts we have or ignore."""
    by_host: dict[str, list[PageInfo]] = {}
    for info in listings:
        h = host(info.url)
        if h in skip_hosts or h in ignore_hosts:
            continue
        by_host.setdefault(h, []).append(info)
    chosen = []
    for items in by_host.values():
        items.sort(key=lambda i: (-i.score, len(i.url)))
        chosen += items[: config.MAX_CANDIDATES_PER_HOST]
    return sorted(chosen, key=lambda i: -i.score)


def _name(title: str | None) -> str | None:
    if not title:
        return None
    return re.sub(r"\s+", " ", title).strip()[:120] or None


def to_targets(chosen: list[PageInfo], *, now: datetime, taken_ids: set[str]) -> list[dict]:
    """Targets in the contracts/target.schema.json format: the crawler's five fields plus a name."""
    out, used = [], set(taken_ids)
    stamp = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    for info in chosen:
        base = suggest_source_id(info.url)
        sid, n = base, 2
        while sid in used:
            sid, n = f"{base}_{n}", n + 1
        used.add(sid)
        target = {"source_id": sid, "url": info.url, "kind": "html", "geo_hint": None, "discovered_at": stamp}
        if _name(info.title):
            target["name"] = _name(info.title)
        out.append(target)
    return out


def report(result: CrawlResult, chosen: list[PageInfo], targets: list[dict], *, now: datetime) -> dict:
    return {
        "crawled_at": now.isoformat(timespec="seconds"),
        "seconds": result.seconds,
        "stopped": result.stopped,
        "pages": len(result.visits),
        "errors": sum(v.status == "error" for v in result.visits),
        "listings_found": len(result.listings),
        "candidates": len(targets),
        "skipped": result.skipped,
        "chosen": [dict(asdict(i), source_id=t["source_id"]) for i, t in zip(chosen, targets)],
        "visits": [{"url": v.url, "depth": v.depth, "status": v.status, "detail": v.detail} for v in result.visits],
    }
