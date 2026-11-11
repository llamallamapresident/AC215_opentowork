"""Fetch pages politely: robots.txt, a delay per host, an honest User-Agent.

The same rules as extractor/fetch.py, kept separate so the crawler is its own
service: no retries (a page that fails is skipped and the crawl moves on), no
disguising the client, and nothing but HTML is read.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

import config


class FetchError(Exception):
    pass


@dataclass
class Page:
    url: str        # final URL, after redirects
    html: str


class Fetcher:
    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(
            headers={"User-Agent": config.USER_AGENT, "Accept": "text/html,application/xhtml+xml",
                     "Accept-Language": "en-US,en;q=0.8"},
            timeout=config.FETCH_TIMEOUT_S,
            follow_redirects=True,
        )
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self.requests = 0

    def close(self) -> None:
        self.client.close()

    def allowed(self, url: str) -> bool:
        robots = self._robots_for(url)
        return robots is None or robots.can_fetch(config.USER_AGENT, url)

    def get(self, url: str) -> Page:
        if not self.allowed(url):
            raise FetchError("robots.txt disallows it")
        self._wait(url)
        self.requests += 1
        try:
            response = self.client.get(url)
        except httpx.HTTPError as exc:
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code}")
        kind = response.headers.get("content-type", "")
        if kind and "html" not in kind.lower():
            raise FetchError(f"not HTML ({kind.split(';')[0]})")
        body = response.content[: config.MAX_PAGE_BYTES].decode(response.encoding or "utf-8", "replace")
        return Page(str(response.url), body)

    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                self._wait(origin)
                response = self.client.get(f"{origin}/robots.txt")
                parser.parse(response.text.splitlines() if response.status_code == 200 else [])
            except httpx.HTTPError:
                parser = None   # unreachable robots.txt: the page fetch will fail on its own
            self._robots[origin] = parser
        return self._robots[origin]

    def ready_in(self, url: str) -> float:
        """Seconds until this host may be asked again (0 when it may now). Lets the
        crawl read another host instead of sleeping through a long Crawl-delay."""
        parts = urlsplit(url)
        robots = self._robots.get(f"{parts.scheme}://{parts.netloc}")
        delay = config.MIN_HOST_DELAY_S
        if robots is not None:
            delay = max(delay, float(robots.crawl_delay(config.USER_AGENT) or 0))
        return max(0.0, self._last.get(parts.netloc, 0) + delay - time.monotonic())

    def _wait(self, url: str) -> None:
        host = urlsplit(url).netloc
        delay = config.MIN_HOST_DELAY_S
        robots = self._robots.get(f"{urlsplit(url).scheme}://{host}")
        if robots is not None:
            delay = max(delay, float(robots.crawl_delay(config.USER_AGENT) or 0))
        wait = self._last.get(host, 0) + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()
