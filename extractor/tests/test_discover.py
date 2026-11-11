"""discover.py: proposing targets for new sites and fixes for broken ones.

No network and no model: httpx.MockTransport plays every site, the gateway and
its model. The model's answer depends on which schema the request asks for:
SourceProfile (the site profile) or EventList (the trial extraction).
"""
import json

import httpx
import pytest

import config
import discover
import history
from cache import Cache
from conftest import load
from fetch import Fetcher
from test_llm_pipeline import NOW, PAGE_URL, model_events

PROFILE = {"is_event_listing": True, "reason": "A list of dated career events.",
           "name": "Mignone Center for Career Success", "category": "career",
           "timezone": "America/New_York", "events_on_page": 10}


class FakeWeb:
    """routes: (url prefix, response) pairs, first match wins. Anything else is a 404."""

    def __init__(self, routes, *, mode="proxy", profile=PROFILE):
        self.routes = routes
        self.mode = mode
        self.profile = profile
        self.calls: list[str] = []          # schema name of every model call

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url.endswith("/health"):
            return httpx.Response(200, json={"mode": self.mode})
        if url.endswith("/v1/chat/completions"):
            name = json.loads(request.content)["response_format"]["json_schema"]["name"]
            self.calls.append(name)
            answer = self.profile if name == "SourceProfile" else {"events": model_events()}
            return httpx.Response(200, json={
                "choices": [{"message": {"role": "assistant", "content": json.dumps(answer)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            })
        for prefix, response in self.routes:
            if url.startswith(prefix):
                return response() if callable(response) else response
        return httpx.Response(404)


@pytest.fixture
def make_tools(tmp_path, event_schema, monkeypatch):
    monkeypatch.setattr(config, "MIN_HOST_DELAY_S", 0)
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(config, "REJECTED_FILE", tmp_path / "rejected.json")
    # Never a real browser in tests, whether or not Playwright is installed.
    monkeypatch.setattr(Fetcher, "playwright_available", staticmethod(lambda: False))

    def build(web: FakeWeb, *, run_trial=True):
        client = httpx.Client(transport=httpx.MockTransport(web))
        cache = Cache(tmp_path / "cache")
        return discover.Tools(fetcher=Fetcher(cache, client=client), http=client, cache=cache,
                              event_schema=event_schema, now=NOW, mode=web.mode, run_trial=run_trial)
    return build


def html(body: str, title="Events") -> httpx.Response:
    return httpx.Response(200, text=f"<html><head><title>{title}</title></head><body>{body}</body></html>")


# -- sniffing ----------------------------------------------------------------------

def test_source_id_from_host():
    assert discover.suggest_source_id("https://events.seas.harvard.edu/") == "harvard_seas"
    assert discover.suggest_source_id("https://www.hks.harvard.edu/more/events") == "harvard_hks"
    assert discover.suggest_source_id("https://careerservices.fas.harvard.edu/events/") == \
        "harvard_fas_careerservices"
    assert discover.suggest_source_id("https://calendar.mit.edu/") == "mit"


def test_localist_is_confirmed_through_its_api(make_tools):
    web = FakeWeb([
        ("https://events.example.edu/api/2/events", httpx.Response(200, text=load("localist_seas.json"))),
        ("https://events.example.edu/", html('<script src="https://localist.com/widget.js"></script>')),
    ])
    det, _ = discover.sniff("https://events.example.edu/calendar", "x", make_tools(web).fetcher, NOW)
    assert (det.parse, det.url) == ("localist", "https://events.example.edu/")


def test_platform_markers_alone_are_not_enough(make_tools):
    # Tribe markers but an API that refuses us (HSPH): fall through to the LLM.
    web = FakeWeb([
        ("https://hsph.example.edu/wp-json/", httpx.Response(403)),
        ("https://hsph.example.edu/", html('<div class="tribe-events-c-subscribe">' + "Talk on Monday. " * 60)),
    ])
    det, doc = discover.sniff("https://hsph.example.edu/events/", "x", make_tools(web).fetcher, NOW)
    assert det.parse == "llm" and doc is not None
    assert any("Tribe markers" in e and "403" in e for e in det.evidence)


def test_trumba_spud_becomes_its_feed(make_tools):
    web = FakeWeb([
        ("https://www.trumba.com/calendars/gazette.json", httpx.Response(200, text=load("trumba_gazette.json"))),
        ("https://news.example.edu/", html('<script>$Trumba.addSpud({ webName: "gazette", spudType: "main" });</script>')),
    ])
    det, _ = discover.sniff("https://news.example.edu/calendar/", "x", make_tools(web).fetcher, NOW)
    assert (det.parse, det.url) == ("trumba", "https://www.trumba.com/calendars/gazette.json")


def test_main_trumba_calendar_wins_over_a_sidebar(make_tools):
    # The Gazette page embeds "_ongoing_events" once (first) and "gazette" five times.
    spud = '<script>$Trumba.addSpud({{ webName: "{}" }});</script>'
    web = FakeWeb([
        ("https://www.trumba.com/calendars/", httpx.Response(200, text=load("trumba_gazette.json"))),
        ("https://news.example.edu/", html(spud.format("_ongoing_events") + spud.format("gazette") * 5)),
    ])
    det, _ = discover.sniff("https://news.example.edu/calendar/", "x", make_tools(web).fetcher, NOW)
    assert det.url == "https://www.trumba.com/calendars/gazette.json"


def test_ics_link_on_the_page(make_tools):
    web = FakeWeb([
        ("https://lib.example.edu/feed.ics", httpx.Response(200, text=load("libcal.ics"))),
        ("https://lib.example.edu/", html('<a href="/musical-theatre">Musicals</a> <a href="webcal://lib.example.edu/feed.ics">Subscribe</a>')),
    ])
    det, _ = discover.sniff("https://lib.example.edu/calendar", "x", make_tools(web).fetcher, NOW)
    assert (det.parse, det.url) == ("ics", "https://lib.example.edu/feed.ics")


def test_feed_url_is_recognized_without_a_page(make_tools):
    web = FakeWeb([("https://www.trumba.com/calendars/gazette.json", httpx.Response(200, text=load("trumba_gazette.json")))])
    det, doc = discover.sniff("https://www.trumba.com/calendars/gazette.json", "x", make_tools(web).fetcher, NOW)
    assert det.parse == "trumba" and doc is None


def test_event_markup_means_jsonld(make_tools):
    markup = {"@context": "https://schema.org", "@type": "Event", "name": "Opening Reception",
              "startDate": "2026-10-20T18:00:00-04:00", "location": {"@type": "Place", "name": "Hall"}}
    web = FakeWeb([("https://arts.example.edu/", html(
        f'<script type="application/ld+json">{json.dumps(markup)}</script>'))])
    det, _ = discover.sniff("https://arts.example.edu/events", "x", make_tools(web).fetcher, NOW)
    assert det.parse == "jsonld"


def test_empty_page_suggests_playwright(make_tools):
    web = FakeWeb([("https://js.example.edu/", html('<div id="app"></div>'))])
    det, _ = discover.sniff("https://js.example.edu/events", "x", make_tools(web).fetcher, NOW)
    assert det.parse == "llm" and any("playwright" in e for e in det.evidence)
    assert det.fetch == "httpx"                               # not installed: only a hint


RENDERED = html("<main>" + "".join(
    f"<div><h3>Talk {i}</h3><p>Nov {10 + i}, 2026, 4:00 PM</p></div>" for i in range(6)) + "</main>")


def test_a_list_built_in_javascript_is_rendered(make_tools, monkeypatch):
    web = FakeWeb([("https://js.example.edu/", html('<div id="app">Loading…</div>'))])
    tools = make_tools(web)
    monkeypatch.setattr(Fetcher, "playwright_available", staticmethod(lambda: True))
    calls = []

    def fake_render(self, url):
        calls.append(url)
        self.last_actions = ["refused cookies"]
        return url, RENDERED.text
    monkeypatch.setattr(Fetcher, "_get_playwright", fake_render)
    det, doc = discover.sniff("https://js.example.edu/events", "x", tools.fetcher, NOW)
    assert (det.parse, det.fetch) == ("llm", "playwright")
    assert calls == ["https://js.example.edu/events"] and "Talk 3" in doc.body
    assert any("0 dates" in e and "refused cookies" in e for e in det.evidence)


def test_rendering_that_adds_nothing_keeps_httpx(make_tools, monkeypatch):
    web = FakeWeb([("https://js.example.edu/", html("<p>About our programs.</p>"))])
    tools = make_tools(web)
    monkeypatch.setattr(Fetcher, "playwright_available", staticmethod(lambda: True))
    monkeypatch.setattr(Fetcher, "_get_playwright", lambda self, url: (url, html("<p>Still no dates.</p>").text))
    det, _ = discover.sniff("https://js.example.edu/events", "x", tools.fetcher, NOW)
    assert det.fetch == "httpx" and any("not worth a browser" in e for e in det.evidence)


def test_date_count():
    assert discover.date_count("Nov 12 · November 13, 2026 · 11/14 · 2026-11-15 · 16 Nov") == 5
    assert discover.date_count("Our programs run every year.") == 0


# -- whole proposals ---------------------------------------------------------------

def career_web(**kwargs) -> FakeWeb:
    return FakeWeb([(PAGE_URL, httpx.Response(200, text=load("career_services.html")))], **kwargs)


def test_discover_writes_a_reviewable_proposal(make_tools, tmp_path):
    web = career_web()
    proposal = discover.discover(PAGE_URL, make_tools(web), source_id="harvard_ocs_new",
                                 targets_path=tmp_path / "none.json")
    target = proposal["target"]
    assert target["parse"] == "llm" and target["url"] == PAGE_URL
    assert target["category"] == "career" and target["timezone"] == "America/New_York"
    assert target["name"] == "Mignone Center for Career Success"
    assert web.calls == ["SourceProfile", "EventList"]      # profile, then one capped trial page

    trial = proposal["trial"]
    assert (trial["status"], trial["found"], trial["accepted"], trial["rejected"]) == ("dry-run", 3, 2, 1)
    assert trial["sample"] and "not found in the page text" in next(iter(trial["rejection_reasons"]))
    assert proposal["warnings"] == []

    path = discover.write_pending(proposal)
    assert path == config.PENDING_DIR / "harvard_ocs_new.json"
    assert json.loads(path.read_text(encoding="utf-8"))["target"] == target
    assert not (tmp_path / "none.json").exists()           # targets are never written


def test_discover_flags_a_source_id_already_taken(make_tools, tmp_path):
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps([{"source_id": "harvard_ocs", "url": "https://other.example.edu/", "kind": "html"}]))
    proposal = discover.discover(PAGE_URL, make_tools(career_web(), run_trial=False),
                                 source_id="harvard_ocs", targets_path=targets)
    assert "already in" in proposal["notes"][0]
    assert proposal["trial"] is None


def test_model_doubts_become_warnings(make_tools, tmp_path):
    web = career_web(profile=dict(PROFILE, is_event_listing=False, reason="It is a news article.",
                                  category="mixed", timezone="Not/AZone"))
    proposal = discover.discover(PAGE_URL, make_tools(web, run_trial=False), targets_path=tmp_path / "x")
    assert "does not think this page lists events" in proposal["warnings"][0]
    assert "category" not in proposal["target"]                       # mixed: guessed per event
    assert proposal["target"]["timezone"] == "America/New_York"       # invalid zone ignored


def test_stub_mode_makes_no_model_call(make_tools, tmp_path):
    web = career_web(mode="stub")
    proposal = discover.discover(PAGE_URL, make_tools(web), targets_path=tmp_path / "x")
    assert web.calls == []
    assert proposal["profile"]["used_model"] is False and proposal["target"].get("name")
    assert proposal["trial"]["status"] == "skipped"
    assert any("stub mode" in w for w in proposal["warnings"])


def test_heal_proposes_the_platform_api_and_compares_trials(make_tools):
    site = "https://events.example.edu/"
    web = FakeWeb([
        (site + "api/2/events", httpx.Response(200, text=load("localist_seas.json"))),
        (site, html('<p>Powered by Localist</p>' + "<p>Seminar on Tuesday.</p>" * 40)),
    ])
    current = {"source_id": "harvard_seas", "name": "SEAS", "url": site, "kind": "html",
               "geo_hint": None, "parse": "llm", "category": "academic"}
    proposal = discover.heal(current, make_tools(web), anomaly={"reasons": ["accepted events fell"]})
    assert proposal["action"] == "fix"
    assert proposal["diff"]["parse"] == ["llm", "localist"]
    assert set(proposal["diff"]) == {"parse"}                 # name/category kept, no default noise
    assert proposal["target"]["name"] == "SEAS" and proposal["target"]["category"] == "academic"
    assert proposal["trial"]["method"] == "localist" and proposal["trial"]["accepted"] > 0
    assert proposal["trial_current"]["method"] == "llm"
    assert proposal["anomaly"] == {"reasons": ["accepted events fell"]}


def test_heal_with_nothing_to_change_says_so(make_tools):
    web = career_web()
    current = {"source_id": "harvard_ocs", "url": PAGE_URL, "kind": "html", "geo_hint": None,
               "parse": "llm", "category": "career", "name": "Career Services"}
    proposal = discover.heal(current, make_tools(web), anomaly=None)
    assert proposal["diff"] == {}
    assert proposal["trial"] is proposal["trial_current"]     # one trial, not two
    assert "same target" in proposal["notes"][0]


def test_heal_leaves_parse_auto_alone(make_tools):
    current = {"source_id": "harvard_x", "url": PAGE_URL, "kind": "html", "parse": "auto"}
    proposal = discover.heal(current, make_tools(career_web(), run_trial=False), anomaly=None)
    assert "parse" not in proposal["diff"]


def test_discover_many_turns_crawler_candidates_into_proposals(make_tools, tmp_path):
    feed = "https://www.trumba.com/calendars/gazette.json"
    web = FakeWeb([
        (PAGE_URL, httpx.Response(200, text=load("career_services.html"))),
        ("https://www.trumba.com/calendars/", httpx.Response(200, text=load("trumba_gazette.json"))),
        ("https://dept.example.edu/", html('<script>$Trumba.addSpud({ webName: "gazette" });</script>')),
    ])
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps([{"source_id": "harvard_gazette", "url": feed, "kind": "html"}]))
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps([
        {"source_id": "harvard_fas_careerservices", "url": PAGE_URL, "kind": "html", "name": "Crawled name"},
        {"source_id": "example_dept", "url": "https://dept.example.edu/events", "kind": "html"},  # the Gazette again
        {"source_id": "already_pending", "url": "https://pending.example.edu/", "kind": "html"},
    ]))
    pending = config.PENDING_DIR
    pending.mkdir(parents=True)
    (pending / "already_pending.json").write_text("{}")

    status = discover.discover_many(candidates, make_tools(web, run_trial=False), targets_path=targets)
    assert status == 0
    assert sorted(p.name for p in pending.glob("*.json")) == ["already_pending.json", "harvard_fas_careerservices.json"]
    proposal = json.loads((pending / "harvard_fas_careerservices.json").read_text(encoding="utf-8"))
    assert proposal["crawled_url"] == PAGE_URL and proposal["target"]["parse"] == "llm"


def test_discover_many_stops_at_the_limit(make_tools, tmp_path):
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps([{"source_id": f"s{i}", "url": PAGE_URL, "kind": "html"} for i in range(3)]))
    discover.discover_many(candidates, make_tools(career_web(), run_trial=False),
                           targets_path=tmp_path / "none.json", limit=2)
    assert len(list(config.PENDING_DIR.glob("*.json"))) == 2


def test_heal_inputs_attach_the_anomaly(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps([{"source_id": "s", "url": PAGE_URL, "kind": "html"}]))
    for accepted in (40, 41, 39, 3):
        history.append(tmp_path, "r", type("R", (), dict(source_id="s", url=PAGE_URL, status="ok", method="llm",
                                                         candidates=accepted, accepted=accepted, rejected=0)))
    [(current, anomaly)] = discover.heal_inputs("s", targets)
    assert current["url"] == PAGE_URL and "fell to 3" in anomaly["reasons"][0]
    assert discover.heal_inputs("missing", targets) == []
