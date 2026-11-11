"""Fetch documents politely, snapshot them, and replay snapshots offline.

No retries: a failed fetch fails the target, which lands in the run's
failed.json for a later re-run. Pages are cheap to fetch again; the point is
that one flaky site never stalls or multiplies a run.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

import config
import render
from cache import Cache

log = logging.getLogger("extractor")


class FetchError(Exception):
    pass


@dataclass
class Document:
    url: str            # final URL, after redirects
    body: str
    content_type: str   # "html", "json", or "ics"
    from_snapshot: bool = False


class Fetcher:
    def __init__(self, cache: Cache, offline: bool = False, client: httpx.Client | None = None):
        self.cache = cache
        self.offline = offline
        self.client = client or httpx.Client(
            headers={"User-Agent": config.USER_AGENT, "Accept-Language": "en-US,en;q=0.8"},
            timeout=config.FETCH_TIMEOUT_S,
            follow_redirects=True,
        )
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last_request: dict[str, float] = {}
        self._browser = None
        self.last_actions: list[str] = []   # what render.py did on the last rendered page

    def close(self) -> None:
        self.client.close()
        if self._browser is not None:
            self._browser.close()
            self._playwright.stop()

    def get(self, source_id: str, url: str, *, method: str = "httpx", expect: str = "html") -> Document:
        """Fetch url (or replay its latest snapshot when offline) and snapshot the body."""
        if self.offline:
            snap = self.cache.latest_snapshot(source_id, url)
            if snap is None:
                raise FetchError(f"offline and no snapshot of {url}")
            return Document(url, snap.read_text(encoding="utf-8"), expect, from_snapshot=True)

        self._check_robots(url)
        self._wait_for_host(url)
        if method == "playwright":
            final_url, body = self._get_playwright(url)
        else:
            final_url, body = self._get_httpx(url)
        self.cache.save_snapshot(source_id, url, body, expect if expect in ("json", "ics") else "html")
        return Document(final_url, body, expect)

    # -- transports --------------------------------------------------------

    def _get_httpx(self, url: str) -> tuple[str, str]:
        try:
            response = self.client.get(url)
        except httpx.HTTPError as exc:
            raise FetchError(f"{type(exc).__name__} fetching {url}: {exc}") from exc
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code} fetching {url}")
        return str(response.url), response.text

    def _get_playwright(self, url: str) -> tuple[str, str]:
        if self._browser is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as exc:
                raise FetchError(
                    "target needs playwright, which is not installed "
                    "(pip install playwright && playwright install chromium, or build the "
                    "image with INSTALL_PLAYWRIGHT=true)"
                ) from exc
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch()
        try:
            page, status = render.render(self._browser, url)
        except Exception as exc:  # playwright raises its own error types
            raise FetchError(f"playwright failed on {url}: {exc}") from exc
        if status is not None and status >= 400:
            raise FetchError(f"HTTP {status} fetching {url}")
        if page.actions:
            log.info("rendered %s: %s", url, "; ".join(page.actions))
        self.last_actions = page.actions
        return page.url, page.html

    @staticmethod
    def playwright_available() -> bool:
        try:
            import playwright.sync_api  # noqa: F401
        except ImportError:
            return False
        return True

    # -- politeness --------------------------------------------------------

    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = RobotFileParser()
            try:
                response = self.client.get(f"{origin}/robots.txt")
                # No robots.txt (or an error page) means no restrictions.
                parser.parse(response.text.splitlines() if response.status_code == 200 else [])
            except httpx.HTTPError:
                parser = None
            self._robots[origin] = parser
        return self._robots[origin]

    def _check_robots(self, url: str) -> None:
        robots = self._robots_for(url)
        if robots is not None and not robots.can_fetch(config.USER_AGENT, url):
            raise FetchError(f"robots.txt disallows {url}")

    def _wait_for_host(self, url: str) -> None:
        host = urlsplit(url).netloc
        robots = self._robots_for(url)
        delay = config.MIN_HOST_DELAY_S
        if robots is not None:
            delay = max(delay, float(robots.crawl_delay(config.USER_AGENT) or 0))
        wait = self._last_request.get(host, 0) + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_request[host] = time.monotonic()
