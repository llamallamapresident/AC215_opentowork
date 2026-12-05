"""The LLM path and the pipeline around it, with fake gateway and backend.

No network and no model: httpx.MockTransport answers every request. The page
is the saved Career Services listing (llm-service/eval/pages, 2026-10-12).
"""
import json
from datetime import datetime, timezone

import httpx
import pytest

import config
from cache import Cache
from conftest import load
from fetch import Fetcher
from parsers import llm
from pipeline import Context, run_target
from report import RunReport
from targets import Target
from validate import Checker

PAGE_URL = "https://careerservices.fas.harvard.edu/events/"
GRID_URL = ("https://careerservices.fas.harvard.edu/events/2026/10/09/"
            "harvard-grid-new-england-i-corps-spark-program-general-sector/")
NOW = datetime(2026, 10, 12, 12, tzinfo=timezone.utc)


def model_events():
    base = {"description": None, "category": "career", "location": None, "event_url": None,
            "rsvp_url": None, "image_url": None, "registration": "unknown", "tags": []}
    return [
        dict(base, title="Harvard Grid: New England I-Corps Spark Program (General Sector)",
             start_local="2026-10-09T13:00", end_local="2026-10-30T16:00", event_url=GRID_URL,
             location={"name": "Virtual", "address": None, "lat": None, "lng": None}),
        # After DST ends: the offset must come out as -05:00.
        dict(base, title="Defense Intelligence Agency : Virtual Information Session",
             start_local="2026-11-04T15:00", end_local="2026-11-04T16:30", registration="walk_in",
             rsvp_url="https://invented.example.com/register"),
        # Not on the page at all.
        dict(base, title="Quantum Basket Weaving Mixer", start_local="2026-10-20T18:00", end_local=None),
    ]


class FakeServices:
    """Serves the page, robots.txt, the gateway, and the backend."""

    def __init__(self, mode="proxy"):
        self.mode = mode
        self.llm_calls = 0
        self.posted: list[dict] = []
        self.last_request_body = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url == PAGE_URL:
            return httpx.Response(200, text=load("career_services.html"))
        if url.endswith("/health"):
            return httpx.Response(200, json={"mode": self.mode})
        if url.endswith("/v1/chat/completions"):
            self.llm_calls += 1
            self.last_request_body = json.loads(request.content)
            content = json.dumps({"events": model_events()})
            return httpx.Response(200, headers={"X-Yardbird-Retries": "0"}, json={
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
            })
        if url.endswith("/api/v1/events/ingest"):
            batch = json.loads(request.content)
            self.posted.extend(batch)
            return httpx.Response(200, json={"inserted": len(batch), "updated": 0})
        return httpx.Response(404)


@pytest.fixture
def make_ctx(tmp_path, event_schema, monkeypatch):
    monkeypatch.setattr(config, "MIN_HOST_DELAY_S", 0)

    def build(services: FakeServices, **kwargs):
        client = httpx.Client(transport=httpx.MockTransport(services))
        cache = Cache(tmp_path / "cache")
        return Context(
            fetcher=Fetcher(cache, client=client), http=client, cache=cache,
            checker=Checker(event_schema, NOW), report=RunReport(tmp_path / "cache"),
            event_schema=event_schema, now=NOW, extracted_at=NOW.isoformat(), **kwargs,
        )
    return build


TARGET = Target(source_id="harvard_ocs", url=PAGE_URL, parse="llm", category="career")


def test_prepare_keeps_links_and_drops_chrome():
    page = llm.prepare(load("career_services.html"), PAGE_URL)
    assert "Defense Intelligence Agency" in page.text
    assert f"]({GRID_URL})" in page.text
    assert GRID_URL in page.urls
    assert "<script" not in page.text
    assert len(page.text) < len(load("career_services.html")) / 3


def test_response_schema_follows_the_contract(event_schema):
    schema = llm.response_schema(event_schema)
    item = schema["properties"]["events"]["items"]
    assert item["properties"]["category"] == event_schema["properties"]["category"]
    assert "format" not in json.dumps(item["properties"]["event_url"])   # see module docstring
    assert set(item["required"]) == set(item["properties"])


def test_llm_target_end_to_end(make_ctx):
    services = FakeServices()
    ctx = make_ctx(services)
    result = run_target(TARGET, ctx)

    assert result.status == "ok", result.detail
    assert (result.candidates, result.accepted, result.rejected) == (3, 2, 1)
    assert services.llm_calls == 1
    assert services.last_request_body["response_format"]["type"] == "json_schema"
    assert "America/New_York" in services.last_request_body["messages"][1]["content"]

    by_title = {e["title"]: e for e in services.posted}
    grid = by_title["Harvard Grid: New England I-Corps Spark Program (General Sector)"]
    assert grid["start_time"] == "2026-10-09T13:00:00-04:00"
    assert grid["source_url"] == GRID_URL
    assert grid["source_id"] == "harvard_ocs" and grid["category"] == "career"

    dia = by_title["Defense Intelligence Agency : Virtual Information Session"]
    assert dia["start_time"] == "2026-11-04T15:00:00-05:00"
    assert "rsvp_url" not in dia                # invented link dropped
    assert "walk-in" in dia["tags"]
    assert dia["source_url"] == PAGE_URL           # no event link: falls back to the listing
    assert dia["external_id"].startswith("h-")

    rejected = [json.loads(line) for line in (ctx.report.dir / "rejected.jsonl").read_text().splitlines()]
    assert "not found in the page text" in rejected[0]["reasons"][0]


def test_unchanged_page_reuses_extraction_without_llm_call(make_ctx):
    services = FakeServices()
    run_target(TARGET, make_ctx(services))
    second = run_target(TARGET, make_ctx(services))
    assert services.llm_calls == 1
    assert second.status == "ok" and second.accepted == 2
    assert "reused last extraction" in second.detail
    assert len(services.posted) == 4               # posted again: ingest upserts

    run_target(TARGET, make_ctx(services, force=True))
    assert services.llm_calls == 2


def test_stub_gateway_is_not_fed_to_the_backend(make_ctx):
    services = FakeServices(mode="stub")
    result = run_target(TARGET, make_ctx(services))
    assert result.status == "skipped" and "stub mode" in result.detail
    assert services.llm_calls == 0 and services.posted == []


def test_gateway_502_fails_the_target_without_retry(make_ctx):
    calls = {"n": 0}
    inner = FakeServices()

    def handler(request):
        if str(request.url).endswith("/v1/chat/completions"):
            calls["n"] += 1
            return httpx.Response(502, json={"detail": "gave up"})
        return inner(request)

    ctx = make_ctx(handler)
    result = run_target(TARGET, ctx)
    assert result.status == "failed" and "502" in result.detail
    assert calls["n"] == 1
    assert ctx.report.failed_targets == [TARGET]
