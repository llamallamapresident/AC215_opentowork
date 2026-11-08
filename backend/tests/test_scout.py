"""Scout (app/scout.py) and POST /me/picks, against a fake gateway.

The fake plays llm-service: /health reports the mode, and the chat completion picks, from
the candidate lines in the prompt, the events whose title carries this test's marker,
plus a duplicate and an invented id for the guards to drop. Needs Postgres like the rest
of the suite; the database may hold other events, so the assertions look at the prompt's
lines and at this test's events only.
"""
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import db, main, scout

MARKER = f"Scout test {uuid.uuid4().hex[:6]}"
LONG_REASON = "Because " + "you said you like jazz, " * 12  # well over 200 characters
LINE = re.compile(r"^#(\d+) \| [^|]* \| ([^|]*) \|", re.M)


# --- a fake llm-service ---------------------------------------------------------------

def fake_gateway(*, mode="proxy", chat_status=200, reachable=True):
    """A factory of httpx clients whose transport plays llm-service, and the call log they
    share. A factory, not one client: the route closes its client after each request."""
    calls = {"chat": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if not reachable:
            raise httpx.ConnectError("the fake is down")
        path = request.url.path
        if path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "mode": mode})
        body = json.loads(request.content)
        calls["chat"].append(body)
        if chat_status != 200:
            return httpx.Response(chat_status, json={"detail": "the fake refused"})
        prompt = body["messages"][-1]["content"]
        mine = [int(m.group(1)) for m in LINE.finditer(prompt) if MARKER in m.group(2)]
        picks = [{"event_id": i, "reason": f"You asked for jazz; this is #{i}."} for i in mine[:2]]
        if mine:
            picks.append({"event_id": mine[0], "reason": "A duplicate, to be dropped."})
            picks[0]["reason"] = LONG_REASON
        picks.append({"event_id": 999999999, "reason": "An invented event, to be dropped."})
        content = json.dumps({"picks": picks})
        return httpx.Response(200, json={
            "id": "chatcmpl-fake", "object": "chat.completion", "model": "fake-chat",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 40, "total_tokens": 340},
        }, headers={"X-Yardbird-Retries": "0"})

    return (lambda: httpx.Client(transport=httpx.MockTransport(handler))), calls


# --- fixtures -----------------------------------------------------------------------------

def make_event(days_from_now: float, title: str, **overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    event = {
        "source_id": "harvard_seas",
        "external_id": f"scout-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": f"{title} ({MARKER})",
        "description": "A jazz set in the lounge, with snacks.   Bring a friend.",
        "category": "social",
        "start_time": start.isoformat(timespec="seconds"),
        "end_time": (start + timedelta(hours=2)).isoformat(timespec="seconds"),
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tags": ["free"],
    }
    event.update(overrides)
    return event


@pytest.fixture
def ingest(client):
    keys = []

    def _ingest(*events):
        assert client.post("/api/v1/events/ingest", json=list(events)).status_code == 200
        ids = []
        with db.connect() as conn:
            for e in events:
                keys.append((e["source_id"], e["external_id"]))
                ids.append(conn.execute("SELECT id FROM events WHERE source_id = %s AND external_id = %s",
                                        (e["source_id"], e["external_id"])).fetchone()["id"])
        return ids

    yield _ingest
    with db.connect() as conn:
        for key in keys:
            event_id = conn.execute("SELECT id FROM events WHERE source_id = %s AND external_id = %s", key).fetchone()
            if event_id:
                conn.execute("DELETE FROM interactions WHERE event_id = %s", (event_id["id"],))
            conn.execute("DELETE FROM events WHERE source_id = %s AND external_id = %s", key)


@pytest.fixture
def gateway(monkeypatch):
    """The route's gateway client is the fake; returns its call log."""
    make_client, calls = fake_gateway()
    monkeypatch.setattr(main, "llm_client", make_client)
    return calls


def set_profile(client, auth, **profile):
    body = {"about": "Second-year student who likes jazz.", "interests": ["jazz"], **profile}
    assert client.put("/me/profile", json=body, headers=auth).status_code == 200, body


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


# --- the route's refusals ---------------------------------------------------------------

def test_an_empty_profile_is_422(client, auth, gateway):
    response = client.post("/me/picks", json={"count": 5}, headers=auth)
    assert response.status_code == 422, response.text
    assert "profile" in response.json()["detail"]
    assert gateway["chat"] == []


def test_stub_mode_and_an_unreachable_gateway_are_503(client, auth, monkeypatch):
    # An empty profile is the user's to fix, so it is reported before the gateway is asked.
    monkeypatch.setattr(main, "llm_client", fake_gateway(mode="stub")[0])
    assert client.post("/me/picks", headers=auth).status_code == 422
    set_profile(client, auth)
    monkeypatch.setattr(main, "llm_client", fake_gateway(mode="stub")[0])
    assert client.post("/me/picks", headers=auth).status_code == 503
    monkeypatch.setattr(main, "llm_client", fake_gateway(reachable=False)[0])
    assert client.post("/me/picks", headers=auth).status_code == 503


def test_a_model_failure_is_502(client, auth, ingest, monkeypatch):
    ingest(make_event(3, "Jazz night"))
    set_profile(client, auth)
    monkeypatch.setattr(main, "llm_client", fake_gateway(chat_status=502)[0])
    response = client.post("/me/picks", headers=auth)
    assert response.status_code == 502, response.text


def test_the_count_is_checked(client, auth, gateway):
    assert client.post("/me/picks", json={"count": 0}, headers=auth).status_code == 422
    assert client.post("/me/picks", json={"count": 11}, headers=auth).status_code == 422
    assert client.post("/me/picks", json={"extra": 1}, headers=auth).status_code == 422
    assert client.post("/me/picks").status_code == 401


# --- the picks --------------------------------------------------------------------------

def test_picks_come_from_the_window_only_and_pass_every_guard(client, auth, ingest, gateway):
    soon, later, far, going = ingest(
        make_event(3, "Jazz night"),
        make_event(5, "Jazz brunch"),
        make_event(scout.WINDOW_DAYS + 5, "Jazz next season"),  # outside the window
        make_event(2, "Jazz I am going to"),
    )
    assert client.post(f"/events/{going}/rsvp", json={"status": "going"}, headers=auth).status_code == 204
    set_profile(client, auth, subcategories=["music-concert"], sources=["harvard_seas"])

    response = client.post("/me/picks", json={"count": 5}, headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested"] == 5
    assert body["candidates"] >= 2
    assert datetime.fromisoformat(body["generated_at"]).tzinfo is not None
    # Two picks: the duplicate and the invented id were dropped; the long reason was trimmed.
    assert [p["event"]["id"] for p in body["picks"]] == [soon, later]
    assert len(body["picks"][0]["reason"]) <= scout.REASON_CHARS
    assert body["picks"][0]["reason"].endswith("…")
    assert body["picks"][1]["reason"] == f"You asked for jazz; this is #{later}."
    assert body["picks"][0]["event"]["title"].startswith("Jazz night")
    assert body["picks"][0]["event"]["rsvp_status"] == "none"

    # What the model read: this test's two candidates and not the other two, the profile
    # as words (labels and names, never slugs), the count.
    prompt = gateway["chat"][0]["messages"][-1]["content"]
    listed = {int(m.group(1)) for m in LINE.finditer(prompt) if MARKER in m.group(2)}
    assert listed == {soon, later}
    assert "- Interests: jazz" in prompt
    assert "- More specifically: Music" in prompt and "music-concert" not in prompt
    assert "- Schools and offices they picked: Harvard SEAS" in prompt
    assert "Pick up to 5 events" in prompt
    assert gateway["chat"][0]["response_format"]["json_schema"]["name"] == "ScoutPicks"


def test_one_call_a_day_unless_the_profile_changes_or_more_is_asked(client, auth, ingest, gateway):
    ingest(make_event(3, "Jazz night"), make_event(5, "Jazz brunch"))
    set_profile(client, auth)
    first = client.post("/me/picks", json={"count": 5}, headers=auth).json()
    assert len(gateway["chat"]) == 1

    # Same day, same profile, same or smaller count: the cache answers.
    again = client.post("/me/picks", json={"count": 5}, headers=auth).json()
    assert again["picks"] == first["picks"] and again["generated_at"] == first["generated_at"]
    one = client.post("/me/picks", json={"count": 1}, headers=auth).json()
    assert [p["event"]["id"] for p in one["picks"]] == [first["picks"][0]["event"]["id"]]
    assert one["requested"] == 1
    assert len(gateway["chat"]) == 1

    # More than was made: a new call. A changed profile: a new call.
    client.post("/me/picks", json={"count": 10}, headers=auth)
    assert len(gateway["chat"]) == 2
    set_profile(client, auth, availability="Evenings only.")
    client.post("/me/picks", json={"count": 5}, headers=auth)
    assert len(gateway["chat"]) == 3
    with db.connect() as conn:
        rows = conn.execute("SELECT requested, candidates, model, usage FROM scout_picks WHERE user_id = %s",
                            (user_id(client, auth),)).fetchall()
    assert len(rows) == 1 and rows[0]["model"] == "fake-chat" and rows[0]["usage"]["total_tokens"] == 340


def test_a_cached_pick_that_has_passed_is_left_out(client, auth, ingest, gateway):
    soon, later = ingest(make_event(3, "Jazz night"), make_event(5, "Jazz brunch"))
    set_profile(client, auth)
    assert len(client.post("/me/picks", headers=auth).json()["picks"]) == 2
    with db.connect() as conn:  # the first pick is over now
        conn.execute("UPDATE events SET start_time = now() - interval '2 days', end_time = now() - interval '1 day'"
                     " WHERE id = %s", (soon,))
    body = client.post("/me/picks", headers=auth).json()
    assert [p["event"]["id"] for p in body["picks"]] == [later]
    assert len(gateway["chat"]) == 1  # served from the day's set, not remade


# --- the pieces -------------------------------------------------------------------------

def test_candidate_line_reads_as_one_line(client, auth, ingest):
    (event_id,) = ingest(make_event(3, "Jazz night", description="Line one.\n\nLine two,   with   gaps."))
    with db.connect() as conn:
        rows = [r for r in scout.candidates(conn, user_id(client, auth), datetime.now(timezone.utc)) if r["id"] == event_id]
        labels = {slug: tag["label"] for slug, tag in db.tag_index(conn).items()}
    assert len(rows) == 1
    line = scout.candidate_line(rows[0], labels)
    assert line.startswith(f"#{event_id} | ") and "\n" not in line
    parts = [p.strip() for p in line.split(" | ")]
    assert parts[2] == f"Jazz night ({MARKER})"
    assert parts[5] == "Harvard SEAS"
    assert parts[6] == "Line one. Line two, with gaps."


def test_profile_text_speaks_labels_not_slugs():
    text = scout.profile_text(
        {"about": "New here.", "interests": ["jazz", "film"], "avoid": [], "categories": ["arts"],
         "subcategories": ["film-screening"], "sources": ["harvard_gazette"]},
        labels={"arts": "Arts & Culture", "film-screening": "Film"},
    )
    assert text.splitlines() == [
        "- About them: New here.",
        "- Interests: jazz, film",
        "- Kinds of events they picked: Arts & Culture",
        "- More specifically: Film",
        "- Schools and offices they picked: Harvard Gazette",
    ]
    assert scout.profile_text({}) == "(nothing written yet)"
    assert scout.is_empty_profile({}) and scout.is_empty_profile({"interests": [], "about": ""})
    assert not scout.is_empty_profile({"tags": ["free"]})
    assert scout.profile_hash({"about": "a"}) != scout.profile_hash({"about": "b"})


def test_choose_applies_every_guard():
    rows = [{"id": 1}, {"id": 2}, {"id": 3}]
    parsed = {"picks": [
        {"event_id": "2", "reason": " two "},
        {"event_id": 9, "reason": "unknown"},
        {"event_id": 2, "reason": "again"},
        "junk",
        {"event_id": None, "reason": "none"},
        {"event_id": 1, "reason": "x" * 300},
        {"event_id": 3, "reason": "three"},
    ]}
    chosen = scout.choose(parsed, rows, want=2)
    assert [(row["id"], reason[:3]) for row, reason in chosen] == [(2, "two"), (1, "xxx")]
    assert len(chosen[1][1]) == scout.REASON_CHARS
    assert scout.choose({}, rows, 5) == []
