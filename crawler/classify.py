"""Which links to follow, and which pages are event listings. Plain code, no model.

A link is worth following when its URL or text mentions events ("events",
"calendar", "seminars", ...) and is not obviously something else ("news",
"people", "admissions", ...). A page is an event listing when it shows several
distinct dates *and* several event words, or carries a calendar platform's
markup (Localist, Trumba, The Events Calendar, an .ics link, schema.org Event).
Those are the same platforms extractor/discover.py confirms; the crawler only
spots them, and the extractor decides how to read the page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

import config

# -- URLs --------------------------------------------------------------------------

_SKIP_EXT = re.compile(r"\.(pdf|jpe?g|png|gif|svg|webp|zip|docx?|xlsx?|pptx?|mp[34]|mov|ics|xml|rss|json|css|js)$", re.I)


def normalize(href: str, base: str) -> str | None:
    """An absolute http(s) URL with no query or fragment, or None for links not worth a fetch.

    Queries are dropped on purpose: calendar widgets put dates and filters in them,
    which is how a crawler gets stuck walking month after month of one calendar."""
    href = (href or "").strip()
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    parts = urlsplit(urljoin(base, href))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    path = re.sub(r"/(index|default)\.(html?|php|aspx?)$", "/", parts.path or "/", flags=re.I)
    if _SKIP_EXT.search(path):
        return None
    # One spelling per page: http and https are the same page on every site we read.
    return urlunsplit(("https", parts.hostname.lower(), path, "", ""))


def host(url: str) -> str:
    return urlsplit(url).hostname or ""


def in_domains(url: str, domains: list[str]) -> bool:
    h = host(url)
    return any(h == d or h.endswith("." + d) for d in domains)


# -- links -------------------------------------------------------------------------

_GOOD = re.compile(r"event|calendar|seminar|colloqui|lecture|talks?\b|workshop|happening|whats-?on|"
                   r"upcoming|speaker|symposi|webinar|exhibition", re.I)
_BAD = re.compile(r"news|press|people|faculty|staff|directory|admission|apply|giving|give\b|donat|"
                  r"login|log-in|sign-?in|search|privacy|accessibility|shop|store|past|archive|recent|"
                  r"/tag/|/category/|/author/|feed|wp-content|wp-json|policy|policies|contact|"
                  r"employment|jobs|alumni|magazine|podcast|video|gallery|map\b|academic-calendar|"
                  r"/admin/|fees|tuition|course|pre-college|high-school", re.I)
_DATED = re.compile(r"/20\d\d/\d{1,2}(/|$)|/\d{4}-\d{2}-\d{2}")
# Hosts whose events are not campus events: alumni offices, online courses, giving.
_BAD_HOST = re.compile(r"(^|\.)(alumni|online|giving|shop|store|admissions)\.", re.I)
# One event's own page: /event/<slug>. Its sidebar of other events has dates too, so
# without this it reads like a listing. (/events/<slug> is often a series: kept.)
_SINGLE_EVENT = re.compile(r"/event/[^/]+/?$", re.I)


def link_score(url: str, text: str) -> int:
    """How event-like a link looks. Above 0 is worth a fetch."""
    path = urlsplit(url).path
    if _DATED.search(path) or _SINGLE_EVENT.search(path):
        return -1      # one event's own page or one day of a calendar: never a listing
    score = 0
    if _GOOD.search(path):
        score += 3
    if _GOOD.search(text or ""):
        score += 2
    if _BAD.search(path):
        score -= 4
    return score


def links(html: str, base: str) -> list[tuple[str, str]]:
    """(normalized url, anchor text) for every link on the page, first occurrence kept."""
    soup = BeautifulSoup(html, "lxml")
    seen: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        url = normalize(a["href"], base)
        if url and url not in seen:
            seen[url] = a.get_text(" ", strip=True)[:120]
    return list(seen.items())


# -- pages -------------------------------------------------------------------------

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_MONTH_DAY = re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})\s+{_MONTH}\b", re.I)
_ISO = re.compile(r"\b20\d\d-(\d\d)-(\d\d)\b")
_NUMERIC = re.compile(r"\b(\d{1,2})/(\d{1,2})/(?:20)?\d\d\b")
_EVENT_WORD = re.compile(r"\b(seminar|lecture|talk|workshop|colloquium|webinar|panel|symposium|"
                         r"conference|reception|info(?:rmation)? session|screening|concert|"
                         r"performance|exhibition|book (?:talk|launch)|reading|office hours|"
                         r"meetup|forum|tour|discussion|keynote|fireside chat)s?\b", re.I)
_ICS = re.compile(r"""href=["'][^"']*(\.ics\b|webcal:|ical_subscribe|format=ical)""", re.I)
_JSONLD_EVENT = re.compile(r'"@type"\s*:\s*\[?\s*"(?:\w+)?Event"', re.I)


def _month(name: str) -> int:
    return _MONTHS.index(name[:3].lower()) + 1


def dates(text: str) -> set[tuple[int, int]]:
    """Distinct (month, day) pairs written in the text, in the common formats."""
    found: set[tuple[int, int]] = set()
    for m in _MONTH_DAY.finditer(text):
        found.add((_month(m.group(1)), int(m.group(2))))
    for m in _DAY_MONTH.finditer(text):
        found.add((_month(m.group(2)), int(m.group(1))))
    for m in _ISO.finditer(text):
        found.add((int(m.group(1)), int(m.group(2))))
    for m in _NUMERIC.finditer(text):
        found.add((int(m.group(1)), int(m.group(2))))
    return {(mo, d) for mo, d in found if 1 <= mo <= 12 and 1 <= d <= 31}


def platforms(html: str) -> list[str]:
    low = html.lower()
    out = []
    if "localist" in low:
        out.append("localist")
    if "trumba" in low:
        out.append("trumba")
    if "tribe-events" in low or "/wp-json/tribe/" in low:
        out.append("tribe")
    if _ICS.search(html):
        out.append("ics")
    if _JSONLD_EVENT.search(html):
        out.append("jsonld")
    return out


@dataclass
class PageInfo:
    url: str
    title: str | None
    dates: int
    event_words: int
    platforms: list[str] = field(default_factory=list)
    is_listing: bool = False
    score: float = 0.0
    why: str = ""


def classify(html: str, url: str) -> PageInfo:
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(" ", strip=True)[:200] if soup.title else None
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg"]):
        tag.decompose()
    text = soup.get_text(" ")
    # <time datetime="2026-11-05..."> counts too; the visible text may say "Thu".
    stamps = " ".join(t.get("datetime", "") for t in BeautifulSoup(html, "lxml").find_all("time"))
    n_dates = len(dates(text) | dates(stamps))
    n_words = len(_EVENT_WORD.findall(text))
    found = platforms(html)

    path = urlsplit(url).path
    archive = bool(re.search(r"past|archive|previous", path, re.I))
    single = bool(_SINGLE_EVENT.search(path) or _DATED.search(path))
    # A URL that says news, admissions, fees, alumni... is about that, even when it
    # shows dates (a news page lists articles; a fees page lists deadlines).
    off_topic = not archive and bool(_BAD.search(path) or _BAD_HOST.search(urlsplit(url).hostname or ""))
    by_text = n_dates >= config.MIN_DATES and n_words >= config.MIN_EVENT_WORDS
    # Platform markup is often a site-wide widget (SEAS loads Localist on every page),
    # so it needs some event words too.
    by_platform = bool(found) and n_dates >= 2 and n_words >= 2
    listing = (by_text or by_platform) and not archive and not single and not off_topic
    if archive:
        why = "an archive of past events"
    elif single:
        why = "one event's own page"
    elif off_topic and (by_text or by_platform):
        why = "the URL says it is about something else"
    elif by_text:
        why = f"{n_dates} dates and {n_words} event words"
    elif by_platform:
        why = f"{', '.join(found)} markup and {n_dates} dates"
    else:
        why = f"only {n_dates} dates and {n_words} event words"
    # The page a person would call "the events page" says so in its URL; a homepage
    # with a few featured events is a weaker target than the calendar it links to.
    url_bonus = 10 if _GOOD.search(path) else (-5 if path in ("", "/") else 0)
    score = (min(n_dates, 30) + min(n_words, 20) / 2 + 5 * len(found) + url_bonus) if listing else 0.0
    return PageInfo(url=url, title=title, dates=n_dates, event_words=n_words, platforms=found,
                    is_listing=listing, score=round(score, 1), why=why)
