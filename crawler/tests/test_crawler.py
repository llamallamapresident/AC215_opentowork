"""The crawler, with no network: saved pages and a small fake site.

gsas_calendar.html and hls_academic_calendar.html were saved from the live
sites on 2026-11-05 (scripts and styles stripped). The first is a real events
listing; the second is a page full of dates that is not one.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

import classify
import config
import crawl
import main
from fetch import Fetcher

DATA = Path(__file__).parent / "data"
NOW = datetime(2026, 11, 5, 12, tzinfo=timezone.utc)


def load(name: str) -> str:
    return (DATA / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(config, "MIN_HOST_DELAY_S", 0)


# -- classify ----------------------------------------------------------------------

def test_real_listing_is_a_listing():
    info = classify.classify(load("gsas_calendar.html"), "https://gsas.harvard.edu/calendar")
    assert info.is_listing and info.dates > 50 and info.score > 30


def test_academic_calendar_is_not_a_listing():
    info = classify.classify(load("hls_academic_calendar.html"), "https://hls.harvard.edu/academics/academic-calendar/")
    assert not info.is_listing and info.dates > 20   # lots of dates, few events


def page(body: str, title: str = "Page") -> str:
    return f"<html><head><title>{title}</title></head><body><main>{body}</main></body></html>"


LISTING = page("".join(f"<article><h3>Seminar {i}</h3><time datetime='2026-11-{i:02d}T16:00'>"
                       f"November {i}, 4:00 pm</time><p>A lecture and discussion.</p></article>"
                       for i in range(3, 13)), "Events | Example School")


def test_single_event_page_and_archive_are_not_listings():
    assert not classify.classify(LISTING, "https://x.harvard.edu/event/seminar-3").is_listing
    assert not classify.classify(LISTING, "https://x.harvard.edu/events/past").is_listing
    assert classify.classify(LISTING, "https://x.harvard.edu/events").is_listing


def test_off_topic_urls_are_not_listings():
    assert not classify.classify(LISTING, "https://x.harvard.edu/admin/fees/seminar.php").is_listing
    assert not classify.classify(LISTING, "https://x.harvard.edu/news/").is_listing
    assert not classify.classify(LISTING, "https://x.harvard.edu/programs-events/recent-alumni-events").is_listing
    assert not classify.classify(LISTING, "https://www.alumni.law.harvard.edu/events.html").is_listing


def test_site_wide_platform_widget_alone_is_not_a_listing():
    # SEAS loads Localist on every page: a degree page with three dates is not a calendar.
    html = page('<script src="https://seas.localist.com/widget.js"></script>'
                "<p>Apply by Dec 1, Jan 5 or Feb 2 for the bachelor's degree.</p>")
    assert not classify.classify(html, "https://seas.harvard.edu/computer-science/degree").is_listing


def test_events_page_outscores_a_homepage_with_the_same_content():
    events = classify.classify(LISTING, "https://x.harvard.edu/calendar/")
    home = classify.classify(LISTING, "https://x.harvard.edu/")
    assert events.score > home.score > 0


def test_platform_markup_counts_with_few_dates():
    html = page('<div class="tribe-events">Lecture on Nov 5 and a workshop on Nov 6</div>')
    info = classify.classify(html, "https://x.harvard.edu/whats-on")
    assert info.is_listing and info.platforms == ["tribe"]


def test_dates_in_common_formats():
    found = classify.dates("Thu, Nov 5 · 6 December · 2026-11-07 · 11/08/2026 · May 9th · Mayor 10")
    assert found == {(11, 5), (12, 6), (11, 7), (11, 8), (5, 9)}


def test_link_scores():
    assert classify.link_score("https://x.harvard.edu/events", "Events") > 0
    assert classify.link_score("https://x.harvard.edu/about", "Upcoming talks") > 0
    assert classify.link_score("https://x.harvard.edu/news/events-recap", "News") <= 0
    assert classify.link_score("https://x.harvard.edu/event/one-talk", "One talk") <= 0
    assert classify.link_score("https://x.harvard.edu/events/2026/11/05", "Nov 5") <= 0
    assert classify.link_score("https://x.harvard.edu/admissions", "Apply") <= 0


def test_normalize():
    assert classify.normalize("/events/?month=11#top", "http://X.Harvard.edu/a") == "https://x.harvard.edu/events/"
    assert classify.normalize("index.html", "https://x.harvard.edu/events/") == "https://x.harvard.edu/events/"
    assert classify.normalize("flyer.pdf", "https://x.harvard.edu/") is None
    assert classify.normalize("mailto:a@b.edu", "https://x.harvard.edu/") is None


def test_source_ids():
    assert crawl.suggest_source_id("https://gsas.harvard.edu/calendar") == "harvard_gsas"
    assert crawl.suggest_source_id("https://www.radcliffe.harvard.edu/events") == "harvard_radcliffe"


# -- a whole crawl over a fake site ------------------------------------------------

class FakeSite:
    """www.example.edu links to its events, its news, one event page, a sister site,
    a site we already read, an ignored site, and a page robots.txt forbids."""

    def __init__(self):
        self.fetched: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        self.fetched.append(url)
        pages = {
            "https://www.example.edu/": page(
                '<a href="/events/">Events</a> <a href="/news/">News</a> <a href="/event/one">One</a>'
                '<a href="/private/events">Private events</a> <a href="https://law.example.edu/">Law</a>'
                '<a href="https://known.example.edu/events">Known</a> <a href="https://login.example.edu/">Log in</a>'
                '<a href="https://elsewhere.org/events">Off-domain</a> <a href="/about">About</a>'),
            "https://www.example.edu/events/": LISTING,
            "https://www.example.edu/news/": LISTING,
            "https://law.example.edu/": page('<a href="/calendar">Calendar</a>', "Law School"),
            "https://law.example.edu/calendar": LISTING.replace("Example School", "Law School"),
        }
        if url in pages:
            return httpx.Response(200, text=pages[url], headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)


def seeds(tmp_path) -> Path:
    path = tmp_path / "seeds.json"
    path.write_text(json.dumps({
        "allowed_domains": ["example.edu"],
        "seeds": [{"url": "https://www.example.edu/"}, {"url": "https://elsewhere.org/"}],
        "ignore": [{"host": "login.example.edu", "reason": "login"}],
    }))
    return path


@pytest.fixture
def setup(tmp_path, monkeypatch):
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps([{"source_id": "known", "url": "https://known.example.edu/events", "kind": "html"}]))
    monkeypatch.setattr(config, "TARGETS_FILE", targets)
    monkeypatch.setattr(config, "PENDING_DIR", tmp_path / "pending")
    site = FakeSite()
    return site, Fetcher(httpx.Client(transport=httpx.MockTransport(site)))


def test_crawl_finds_listings_and_respects_the_rules(setup, tmp_path):
    site, fetcher = setup
    summary = main.run(seeds_file=seeds(tmp_path), out_dir=tmp_path / "out", fetcher=fetcher, now=NOW)

    targets = json.loads((tmp_path / "out" / "candidates.json").read_text())
    assert sorted(t["url"] for t in targets) == ["https://law.example.edu/calendar", "https://www.example.edu/events/"]
    assert {t["source_id"] for t in targets} == {"example", "example_law"}
    assert all(t["discovered_at"] == "2026-11-05T12:00:00Z" and t["kind"] == "html" for t in targets)

    assert "https://www.example.edu/news/" not in site.fetched           # not event-like
    assert "https://www.example.edu/event/one" not in site.fetched       # one event's page
    assert "https://www.example.edu/private/events" not in site.fetched  # robots.txt
    assert not any("known.example.edu" in u for u in site.fetched)       # already a target
    assert not any("login.example.edu" in u for u in site.fetched)       # ignored
    assert not any("elsewhere.org" in u for u in site.fetched)           # outside the domains
    assert summary["skipped"]["seed outside allowed_domains"] == 1
    assert summary["listings_found"] == 2


def test_hosts_with_a_pending_proposal_are_not_proposed(setup, tmp_path):
    _, fetcher = setup
    pending = tmp_path / "pending"
    pending.mkdir()
    (pending / "example_law.json").write_text(json.dumps({"target": {"url": "https://law.example.edu/calendar"}}))
    main.run(seeds_file=seeds(tmp_path), out_dir=tmp_path / "out", fetcher=fetcher, now=NOW)
    targets = json.loads((tmp_path / "out" / "candidates.json").read_text())
    assert [t["url"] for t in targets] == ["https://www.example.edu/events/"]


def test_page_budget_per_host(setup, tmp_path, monkeypatch):
    site, fetcher = setup
    monkeypatch.setattr(config, "MAX_PAGES_PER_HOST", 1)
    summary = main.run(seeds_file=seeds(tmp_path), out_dir=tmp_path / "out", fetcher=fetcher, now=NOW)
    assert sum("www.example.edu" in u for u in site.fetched) == 1
    assert summary["skipped"]["host page budget used"] >= 1


def test_a_long_crawl_delay_does_not_hold_up_other_hosts(tmp_path, monkeypatch):
    # www.example.edu asks for an hour between requests (datascience.harvard.edu asks
    # for 30 s). The law school is read meanwhile, and the crawl ends at MAX_SECONDS
    # instead of sleeping an hour.
    monkeypatch.setattr(config, "TARGETS_FILE", tmp_path / "none.json")
    monkeypatch.setattr(config, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(config, "MAX_SECONDS", 1.5)

    class SlowHost(FakeSite):
        def __call__(self, request):
            if str(request.url) == "https://www.example.edu/robots.txt":
                return httpx.Response(200, text="User-agent: *\nCrawl-delay: 3600\n")
            return super().__call__(request)

    site = SlowHost()
    fetcher = Fetcher(httpx.Client(transport=httpx.MockTransport(site)))
    both = tmp_path / "both.json"
    both.write_text(json.dumps({"allowed_domains": ["example.edu"],
                                "seeds": ["https://www.example.edu/", "https://law.example.edu/"]}))
    summary = main.run(seeds_file=both, out_dir=tmp_path / "out", fetcher=fetcher, now=NOW)
    # robots.txt is itself a request, so the slow host's first page is an hour away too.
    assert not any("www.example.edu" in u for u in site.fetched)
    assert "https://law.example.edu/calendar" in site.fetched         # read in the meantime
    assert summary["stopped"].startswith("MAX_SECONDS")


def test_known_source_ids_are_not_reused():
    info = classify.PageInfo(url="https://known.example.edu/calendar", title="  Known   Calendar ", dates=9,
                             event_words=9, is_listing=True, score=20)
    [t] = crawl.to_targets([info], now=NOW, taken_ids={"example_known"})
    assert t["source_id"] == "example_known_2" and t["name"] == "Known Calendar"


def test_known_hosts_include_targets_pending_and_rejected(tmp_path):
    from crawl import known_hosts
    (tmp_path / "targets.json").write_text(json.dumps([{"url": "https://events.seas.harvard.edu/"}]))
    (tmp_path / "pending").mkdir()
    (tmp_path / "pending" / "harvard_gsas.json").write_text(json.dumps(
        {"target": {"url": "https://gsas.harvard.edu/calendar"}, "crawled_url": "https://gsas.harvard.edu/calendar"}))
    (tmp_path / "rejected.json").write_text(json.dumps(
        [{"source_id": "harvard_bkc", "hosts": ["cyber.harvard.edu"], "reason": "past events"}]))
    found = known_hosts(tmp_path / "targets.json", tmp_path / "pending", tmp_path / "rejected.json")
    assert found == {"events.seas.harvard.edu", "gsas.harvard.edu", "cyber.harvard.edu"}
    # No rejected file yet: the other two still count.
    assert known_hosts(tmp_path / "targets.json", tmp_path / "pending", tmp_path / "missing.json") == {
        "events.seas.harvard.edu", "gsas.harvard.edu"}
