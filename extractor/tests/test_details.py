"""details.py: an event's own page fills the description and place its listing left out.

No network and no model: httpx.MockTransport serves the pages and the gateway.
"""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

import config
import details
from cache import Cache
from conftest import doc
from fetch import Fetcher
from normalize import Candidate
from parsers import ics, llm
from report import TargetResult
from targets import Target

LISTING = "https://careers.example.harvard.edu/events/"
EVENT = "https://careers.example.harvard.edu/events/ubs-info-session/"
NOW = datetime(2026, 10, 12, 12, tzinfo=timezone.utc)

EVENT_PAGE = """<html><head><meta name="description" content="UBS invites Harvard students to an info session about banking careers."></head>
<body><main><h1>UBS Global Banking Information Session</h1>
<p>Date: Thursday, October 15, 2026</p>
<p>Location: Sheraton Commander Hotel - Liberty Ballroom, 16 Garden Street, Cambridge, MA 02138</p>
<p>We are excited to invite you to an exclusive on-campus info session with our Global Banking alums.
Hear their career stories and get tips for the Summer 2028 Investment Banking Internships.</p>
</main></body></html>"""


def listing_page() -> llm.PreparedPage:
    html = f'<main><a href="{EVENT}">UBS Global Banking Information Session</a></main>'
    return llm.prepare(html, LISTING)


class Services:
    def __init__(self, answer: dict, page: str = EVENT_PAGE):
        self.answer, self.page = answer, page
        self.fetches = self.llm_calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url == EVENT:
            self.fetches += 1
            return httpx.Response(200, text=self.page, headers={"content-type": "text/html"})
        if url.endswith("/chat/completions"):
            self.llm_calls += 1
            return httpx.Response(200, json={
                "choices": [{"message": {"content": json.dumps(self.answer)}}],
                "usage": {"prompt_tokens": 300, "completion_tokens": 80},
            })
        return httpx.Response(404)


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MIN_HOST_DELAY_S", 0)
    cache = Cache(tmp_path / "cache")

    def go(services: Services, candidate: Candidate, *, mode="proxy", page=None, force=False):
        client = httpx.Client(transport=httpx.MockTransport(services))
        ctx = SimpleNamespace(cache=cache, fetcher=Fetcher(cache, client=client), http=client,
                              llm_mode=mode, force=force, now=NOW)
        target = Target(source_id="harvard_ocs", url=LISTING, kind="html", geo_hint=None,
                        discovered_at="2026-10-12T00:00:00Z", parse="llm")
        result = TargetResult(target.source_id, target.url)
        stats = details.enrich([(candidate, page)], t=target, ctx=ctx, result=result)
        return stats, result

    return go


def llm_candidate(**kwargs) -> Candidate:
    return Candidate(method="llm", title="UBS Global Banking Information Session",
                     start="2026-10-15T15:00", url=EVENT, **kwargs)


def test_model_fills_description_and_place_from_the_event_page(run):
    services = Services({
        "description": "We are excited to invite you to an exclusive on-campus info session with our "
                       "Global Banking alums. Hear their career stories and get tips for the Summer "
                       "2028 Investment Banking Internships.",
        "location_name": "Sheraton Commander Hotel - Liberty Ballroom",
        "location_address": "16 Garden Street, Cambridge, MA 02138",
    })
    c = llm_candidate(description="An info session.")
    stats, result = run(services, c, page=listing_page())
    assert c.description.startswith("We are excited")
    assert c.location_name == "Sheraton Commander Hotel - Liberty Ballroom"
    assert c.location_address == "16 Garden Street, Cambridge, MA 02138"
    assert (stats.read, stats.descriptions, stats.places) == (1, 1, 1)
    assert result.prompt_tokens == 300

    # Read again within DETAIL_MAX_AGE_HOURS: the saved answer, no fetch and no model call.
    again = llm_candidate()
    stats, _ = run(services, again, page=listing_page())
    assert (services.fetches, services.llm_calls, stats.reused) == (1, 1, 1)
    assert again.location_address == "16 Garden Street, Cambridge, MA 02138"


def test_values_not_on_the_page_are_dropped(run):
    services = Services({"description": "A rooftop party with free champagne for everyone.",
                         "location_name": "Widener Library", "location_address": None})
    c = llm_candidate()
    run(services, c, page=listing_page())
    assert c.location_name is None
    # The invented description is dropped; the page's own meta description stands in.
    assert c.description == "UBS invites Harvard students to an info session about banking careers."


def test_a_link_the_listing_does_not_have_is_not_followed(run):
    services = Services({})
    c = llm_candidate()
    c.url = "https://elsewhere.example.com/ubs"
    stats, _ = run(services, c, page=listing_page())
    assert (stats.read, services.fetches) == (0, 0)


def test_stub_mode_asks_no_model(run):
    services = Services({"description": "invented", "location_name": "invented", "location_address": None})
    c = Candidate(method="trumba", title="UBS Global Banking Information Session", start="2026-10-15T15:00",
                  url=EVENT, location_name="Sheraton Commander Hotel")
    run(services, c, mode="stub")
    assert services.llm_calls == 0
    assert c.description == "UBS invites Harvard students to an info session about banking careers."


def test_complete_structured_events_are_left_alone(run):
    services = Services({})
    c = Candidate(method="localist", title="UBS Global Banking Information Session", start="2026-10-15T15:00",
                  url=EVENT, description="Already here.", location_name="Science Center")
    stats, _ = run(services, c)
    assert services.fetches == 0 and stats.read == 0


def test_online_events_are_tagged_virtual(run):
    page = EVENT_PAGE.replace("Location: Sheraton Commander Hotel - Liberty Ballroom, 16 Garden Street, "
                              "Cambridge, MA 02138", "Location: Online via Zoom")
    services = Services({"description": None, "location_name": "Online", "location_address": None}, page)
    c = llm_candidate()
    run(services, c, page=listing_page())
    assert c.location_name == "Online" and "virtual" in c.tags


def test_libcal_names_a_building_once():
    assert ics._dedupe_parts("Widener Library, Widener Library") == "Widener Library"
    assert ics._dedupe_parts("Lamont Library, Room 330") == "Lamont Library, Room 330"


def test_libcal_drops_its_button_label_and_marks_online_sessions():
    events = {c.title: c for c in ics.parse(doc("libcal.ics", "https://libcal.example/ical", "ics"))}
    dash = events["DASH 101: A Brief Intro to Harvard's Open Access Repository (Online)"]
    assert "virtual" in dash.tags and dash.location_name
    assert not any((c.description or "").startswith("Begin Registration") for c in events.values())


def test_markup_cut_short_still_asks_the_model(run):
    markup = ('<script type="application/ld+json">{"@type": "Event", "name": "UBS Global Banking Information '
              'Session", "startDate": "2026-10-15T15:00", "description": "We are excited to invite you..."}</script>')
    page = EVENT_PAGE.replace("<head>", "<head>" + markup)
    services = Services({"description": None, "location_name": "Sheraton Commander Hotel - Liberty Ballroom",
                         "location_address": "16 Garden Street, Cambridge, MA 02138"}, page)
    c = Candidate(method="ics", title="UBS Global Banking Information Session", start="2026-10-15T15:00", url=EVENT)
    run(services, c)
    assert services.llm_calls == 1
    assert c.location_name == "Sheraton Commander Hotel - Liberty Ballroom"
    assert c.description == "We are excited to invite you..."   # the only one there is
