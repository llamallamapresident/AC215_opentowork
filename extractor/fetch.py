"""Fetch documents politely, snapshot them, and replay snapshots offline.

No retries: a failed fetch fails the target, which lands in the run's
failed.json for a later re-run. Pages are cheap to fetch again; the point is
that one flaky site never stalls or multiplies a run.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

import config
from cache import Cache


# ----------------------------------------------------------------------------
# In plain words: every download goes through here
#
#     url --> robots.txt allows it? --> wait if we hit this host < 1 s ago
#         --> download (httpx, or a real browser via Playwright if asked)
#         --> save a copy (snapshot) --> Document(url, body)
#
# With --offline, the download is skipped and the latest snapshot is replayed,
# which is how tests and debugging work without the network.
# ----------------------------------------------------------------------------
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

    def close(self) -> None:
        self.client.close()
        if self._browser is not None:
            self._browser.close()
            self._playwright.stop()

    def get(self, source_id: str, url: str, *, method: str = "httpx", expect: str = "html") -> Document:
        """Fetch url (or replay its latest snapshot when offline) and snapshot the body."""
        # --offline: no network at all, replay the newest saved copy of this URL.
        if self.offline:
            snap = self.cache.latest_snapshot(source_id, url)
            if snap is None:
                raise FetchError(f"offline and no snapshot of {url}")
            return Document(url, snap.read_text(encoding="utf-8"), expect, from_snapshot=True)

        # Politeness first: obey robots.txt, then space out requests to one host.
        self._check_robots(url)
        self._wait_for_host(url)
        if method == "playwright":
            final_url, body = self._get_playwright(url)
        else:
            final_url, body = self._get_httpx(url)
        # Keep a copy of what we downloaded (last 5 per URL), for --offline and new tests.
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
        page = self._browser.new_page(user_agent=config.USER_AGENT)
        try:
            response = page.goto(url, wait_until="networkidle", timeout=config.FETCH_TIMEOUT_S * 1000)
            if response is not None and response.status >= 400:
                raise FetchError(f"HTTP {response.status} fetching {url}")
            return page.url, page.content()
        except FetchError:
            raise
        except Exception as exc:  # playwright raises its own error types
            raise FetchError(f"playwright failed on {url}: {exc}") from exc
        finally:
            page.close()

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

    # Toy example: two requests to events.seas.harvard.edu 0.3 s apart -> sleep 0.7 s
    # before the second one. If robots.txt asks for a longer Crawl-Delay, that wins.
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
