"""Fetch each proposed URL once, so that nothing invented reaches the buffer.

This is a liveness check, not a judgement: does the host resolve, does it answer,
is it a page rather than a file, is it open to us rather than behind a login. The
harder question -- is this really a list of upcoming events -- is the crawler's,
and it answers it properly (crawler/classify.py) on the pages it walks. The
browser's job is to find places worth walking.

One request per candidate, with the same honest user agent as the extractor and
the crawler. Nothing here retries.
"""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx

import config

# Words that mean the page we reached is a door, not a listing.
_CLOSED = ("sign in", "log in", "login", "enable javascript", "access denied",
           "are you a robot", "verify you are human")


def host(url: str) -> str:
    """The comparable host: lowercased, without a leading "www.".

    A site reached both ways is one site. Without this the same listing
    enters the buffer twice (the live run of 2026-12-10 returned
    thebostoncalendar.com and www.thebostoncalendar.com in one batch) and
    the exclusion list misses whichever spelling it was not given.
    """
    name = (urlsplit(url).hostname or "").lower()
    return name[4:] if name.startswith("www.") else name


def looks_like_a_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.hostname) and "." in parts.hostname


def check(url: str, *, client: httpx.Client) -> tuple[bool, str]:
    """(reachable, why not). The reason is kept for the reviewer to read."""
    if not looks_like_a_url(url):
        return False, "not an http(s) URL"
    try:
        response = client.get(url, follow_redirects=True, timeout=config.FETCH_TIMEOUT_S)
    except httpx.HTTPError as exc:
        return False, f"could not be fetched: {type(exc).__name__}"

    if response.status_code >= 400:
        # 403 is its own answer: the site exists and refuses robots, so it is a
        # candidate for a person to look at, not something to crawl (SOURCES.md
        # records several of these at Harvard).
        return False, f"answered {response.status_code}"

    kind = response.headers.get("content-type", "")
    if "html" not in kind.lower():
        return False, f"is not a web page ({kind.split(';')[0] or 'unknown type'})"

    text = response.text[:config.MAX_PAGE_BYTES].lower()
    if len(text) < 500:
        return False, "answered an all but empty page"
    hit = next((word for word in _CLOSED if word in text[:4000]), None)
    if hit:
        return False, f"looks closed to us ({hit!r} near the top)"
    return True, ""


def verify_all(candidates: list[dict], *, client: httpx.Client | None = None) -> tuple[list[dict], list[dict]]:
    """(kept, dropped). Each dropped candidate carries why in "dropped_because"."""
    owned = client is None
    client = client or httpx.Client(headers={"User-Agent": config.USER_AGENT})
    kept, dropped = [], []
    try:
        for candidate in candidates:
            ok, why = check(candidate.get("url", ""), client=client)
            if ok:
                kept.append(candidate)
            else:
                dropped.append({**candidate, "dropped_because": why})
    finally:
        if owned:
            client.close()
    return kept, dropped
