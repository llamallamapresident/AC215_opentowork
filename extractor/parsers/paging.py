"""Finding a listing's next page, for targets read through the LLM.

Listings split their events across pages: Career Services shows 10 per page
across about 17 (/events/page/2/), HKS about 13 (?page=1). Reading only the
first page lost most events, so the pipeline follows the next page until there
is none, the events run past the lookahead window, or MAX_LISTING_PAGES.

The next page is, in order of trust:
  1. <link rel="next"> or <a rel="next">, which WordPress, Drupal and most
     paginating CMSs emit (HKS does);
  2. a link that is this page's URL with its page number plus one, as a
     /page/N/ path segment or a ?page=N query (Career Services has only these).
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

# ----------------------------------------------------------------------------
# In plain words: finding the next page of a listing
#
#     1. a link marked rel="next"          (HKS: /events -> /events?page=1)
#     2. else this URL with page number+1  (Career Services: /events/ -> /events/page/2/)
#     3. else None: this is the last page
# Why it matters: reading only page 1 lost about 94% of Career Services events.
# ----------------------------------------------------------------------------
_PATH_PAGE = re.compile(r"/page/(\d+)/?$")


def _page_number(url: str) -> tuple[str, int | None, str | None]:
    """(url without its page number, the number, where it was: 'path' or 'query').

    The base is normalized (no trailing slash, sorted query) so pages of one listing
    compare equal however each link spells it.
    """
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    path, number, where = parts.path, None, None
    match = _PATH_PAGE.search(path)
    if match:
        path, number, where = path[: match.start()], int(match.group(1)), "path"
    elif "page" in query and query["page"].isdigit():
        number, where = int(query.pop("page")), "query"
    base = urlunsplit((parts.scheme, parts.netloc, path.rstrip("/"), urlencode(sorted(query.items())), ""))
    return base, number, where


def next_page_url(html: str, url: str) -> str | None:
    """The URL of the listing page after this one, or None if this is the last."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["link", "a"], href=True):
        rel = tag.get("rel") or []
        if "next" in [r.lower() for r in (rel if isinstance(rel, list) else rel.split())]:
            nxt = urljoin(url, tag["href"])
            return nxt if nxt != url else None

    base, number, _ = _page_number(url)
    for a in soup.find_all("a", href=True):
        candidate = urljoin(url, a["href"])
        cand_base, cand_number, where = _page_number(candidate)
        if cand_base != base or cand_number is None:
            continue
        # A first page has no number: /page/2/ follows it, and so does ?page=1 on a
        # zero-based pager (?page=0 is the first page there).
        if number is None:
            if (where == "path" and cand_number == 2) or (where == "query" and cand_number == 1):
                return candidate
        elif cand_number == number + 1:
            return candidate
    return None
