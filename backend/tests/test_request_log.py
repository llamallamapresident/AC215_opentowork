"""The per-request log line (app/requestlog.py): one JSON object per request with
the route template, never the raw path, query string or token."""
import json
import logging

import pytest

from app import requestlog


@pytest.fixture
def lines(caplog):
    """Request this after any fixture that makes requests: it starts from a clean log."""
    caplog.set_level(logging.INFO, logger="yardbird.access")
    caplog.clear()

    def read():
        return [json.loads(r.getMessage()) for r in caplog.records if r.name == "yardbird.access"]
    return read


def test_a_request_is_one_structured_line(client, auth, lines):
    resp = client.get("/feed", headers=auth)
    assert resp.status_code == 200
    (line,) = lines()
    assert line["route"] == "/feed" and line["method"] == "GET" and line["status"] == 200
    assert line["severity"] == "INFO" and line["latency_ms"] >= 0
    assert line["httpRequest"] == {"requestMethod": "GET", "status": 200,
                                   "latency": line["httpRequest"]["latency"]}
    assert line["message"].startswith("GET /feed 200 ")


def test_no_query_string_ids_or_token(client, auth, lines):
    client.get("/feed?q=a-private-search", headers=auth)
    client.get("/events/987654321/rsvp-nope", headers=auth)
    client.post("/events/987654321/interaction", json={"action": "like"}, headers=auth)
    text = json.dumps(lines())
    assert "a-private-search" not in text and "987654321" not in text
    assert auth["Authorization"].split()[1] not in text
    routes = [line["route"] for line in lines()]
    assert routes == ["/feed", "<unmatched>", "/events/{event_id}/interaction"]


def test_severity_follows_the_status(client, lines):
    client.get("/feed")  # no token: 401
    (line,) = lines()
    assert line["status"] == 401 and line["severity"] == "WARNING"


def test_successful_health_checks_are_not_logged(client, lines):
    assert client.get("/health").status_code == 200
    assert lines() == []


def test_entry_marks_server_errors():
    line = requestlog.entry("POST", "/ask", 503, 0.25)
    assert line["severity"] == "ERROR" and line["latency_ms"] == 250.0
    assert line["httpRequest"]["latency"] == "0.250s"
