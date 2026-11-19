"""The daily picks pop-up (app/assistant.py: get_daily_picks, daily_picks, mark_seen) and
GET/POST /me/picks, POST /me/picks/seen, against a fake gateway.

The fake's composer (schema DailyPicksAnswer) picks the first three candidates it is
shown, so what it was shown is what these tests read. Pecking Order's scores and the
written profile are faked, as in test_assistant.py; a fixture shows the assistant only
this run's events. Profiles are written with db.set_profile, not PUT /me/profile.
"""
import json
import math
import re
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from psycopg.types.json import Jsonb

from app import assistant, db, llm, main, persona, rag, ranking

PREFIX = f"dp-{uuid.uuid4().hex[:6]}"
EVENT_BLOCK = re.compile(r'<event id="(E\d+)">\n(.*?)\n</event>', re.S)


SLOTS: dict[str, int] = {}  # each word its own dimension: no hash collisions (see test_assistant.py)


def bag_of_words(text: str) -> list[float]:
    vector = [0.0] * 768
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        vector[SLOTS.setdefault(word, len(SLOTS) % 768)] += 1.0
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


class Gateway:
    """llm-service: /health says `mode`; the composer picks the first `pick` candidates."""

    def __init__(self, *, mode="proxy", chat_status=200, pick=3):
        self.mode, self.chat_status, self.pick = mode, chat_status, pick
        self.calls = defaultdict(list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "mode": self.mode})
        body = json.loads(request.content)
        if request.url.path.endswith("/embeddings"):
            self.calls["embeddings"].append(body)
            return httpx.Response(200, json={"object": "list", "model": "fake-embedding", "usage": {},
                                             "data": [{"index": i, "embedding": bag_of_words(t)}
                                                      for i, t in enumerate(body["input"])]})
        name = body["response_format"]["json_schema"]["name"]
        self.calls[name].append(body)
        if self.chat_status != 200:
            return httpx.Response(self.chat_status, json={"detail": "the fake refused"})
        shown = shown_titles(body)
        content = {"picks": [{"ref": f"E{i}", "why": f"You'd like {title}."}
                             for i, title in enumerate(shown[:self.pick], start=1)]}
        return httpx.Response(200, json={
            "object": "chat.completion", "model": "fake-chat",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
        })

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def shown_titles(body: dict) -> list[str]:
    content = body["messages"][-1]["content"]
    return [re.search(r"^Title: (.*)$", block, re.M).group(1) for _, block in EVENT_BLOCK.findall(content)]


TASTE: dict[str, float] = {}
QUERY = {"text": ""}
PERSONALIZED = {"value": True}


def fake_score_rows(conn, user_id, rows, now=None):
    out = [{**row, "score": TASTE.get(row["title"], 0.0), "match_score": 0.0,
            "reasons": [{"kind": "for-you", "label": f"You like {row['title']}", "weight": 1.0}]
            if TASTE.get(row["title"]) else [], "reason": None} for row in rows]
    return sorted(out, key=lambda r: (-r["score"], r["start_time"], r["id"]))


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    llm.reset_model_cache()
    TASTE.clear()
    QUERY["text"] = ""
    PERSONALIZED["value"] = True
    real = db.feed_rows

    def feed_rows(conn, user_id, **kwargs):
        return [r for r in real(conn, user_id, **kwargs) if str(r["external_id"]).startswith(PREFIX)]
    monkeypatch.setattr(db, "feed_rows", feed_rows)
    monkeypatch.setattr(ranking, "score_rows", fake_score_rows)
    monkeypatch.setattr(ranking, "personalized", lambda conn, user_id: PERSONALIZED["value"])
    monkeypatch.setattr(persona, "describe", lambda conn, user_id, now=None: SimpleNamespace(
        text="Wants more of: Jazz.", query=QUERY["text"], hash="p" * 64, personalized=PERSONALIZED["value"]))
    yield
    llm.reset_model_cache()


@pytest.fixture
def gateway(monkeypatch):
    def install(**kwargs):
        fake = Gateway(**kwargs)
        monkeypatch.setattr(main, "llm_client", fake.client)
        llm.reset_model_cache()
        return fake
    return install


def make_event(title, *, hours=30.0, length=1.5, source="harvard_seas", category="social", tags=()):
    start = datetime.now(timezone.utc) + timedelta(hours=hours)
    return {
        "source_id": source, "external_id": f"{PREFIX}-{uuid.uuid4().hex[:10]}",
        "source_url": "https://example.edu/events/x", "title": title, "description": f"About {title}.",
        "category": category, "start_time": start.isoformat(timespec="seconds"),
        "end_time": (start + timedelta(hours=length)).isoformat(timespec="seconds"),
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tags": list(tags),
    }


@pytest.fixture
def ingest(client):
    keys = []

    def _ingest(*events):
        assert client.post("/api/v1/events/ingest", json=list(events)).status_code == 200
        with db.connect() as conn:
            ids = [conn.execute("SELECT id FROM events WHERE source_id = %s AND external_id = %s",
                                (e["source_id"], e["external_id"])).fetchone()["id"] for e in events]
        keys.extend(ids)
        return ids

    yield _ingest
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (keys,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (keys,))


def me(client, auth) -> int:
    return client.get("/me", headers=auth).json()["id"]


def post(client, auth, **body):
    response = client.post("/me/picks", json=body, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def get(client, auth):
    response = client.get("/me/picks", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def ids_of(result) -> list[int]:
    return [p["event"]["id"] for p in result["picks"]]


def today() -> date:
    return assistant.today_for(datetime.now(timezone.utc))


# --- what the picks are made from ----------------------------------------------------------------

def test_picks_come_from_the_next_week_minus_every_exclusion(client, auth, ingest, gateway):
    fake = gateway()
    ok_soon, ok_later, *excluded = ingest(
        make_event("Jazz brunch", hours=26), make_event("Film night", hours=50),
        make_event("Starts within the hour", hours=0.5), make_event("Next month", hours=24 * 9),
        make_event("Going already", hours=28), make_event("Maybe already", hours=29),
        make_event("Hearted already", hours=31), make_event("Not for me", hours=32),
        make_event("Three-day festival", hours=33, length=72),
        make_event("Career fair", hours=34, category="career"),
        make_event("Kennedy School forum", hours=35, source="harvard_hks"),
        make_event("Ticketed gala", hours=36, tags=["ticketed"]))
    going, maybe, hearted, disliked = excluded[2:6]
    for event_id, status in ((going, "going"), (maybe, "interested")):
        assert client.post(f"/events/{event_id}/rsvp", json={"status": status}, headers=auth).status_code == 204
    for event_id, action in ((hearted, "like"), (disliked, "dislike")):
        assert client.post(f"/events/{event_id}/interaction", json={"action": action}, headers=auth).status_code == 204
    with db.connect() as conn:
        db.set_profile(conn, me(client, auth), {"categories": ["arts"], "less_categories": ["career"],
                                                "less_sources": ["harvard_hks"], "less_tags": ["ticketed"]},
                       datetime.now(timezone.utc))

    body = post(client, auth)
    assert shown_titles(fake.calls["DailyPicksAnswer"][0]) == ["Jazz brunch", "Film night"]
    assert ids_of(body) == [ok_soon, ok_later]
    assert [p["why"] for p in body["picks"]] == ["You'd like Jazz brunch.", "You'd like Film night."]
    assert {p["via"] for p in body["picks"]} == {"taste"}
    assert body["status"] == "ready" and body["mode"] == "ai" and body["seen"] is False
    assert body["for_day"] == today().isoformat() and body["refreshes_left"] == 3
    assert datetime.fromisoformat(body["generated_at"]).tzinfo is not None
    assert body["personalized"] is True
    card = body["picks"][0]["event"]
    assert card["title"] == "Jazz brunch" and card.get("score") is None and "friends_going" in card
    # The prompt: the task, the written profile, the date, candidate blocks; never more than 3.
    messages = fake.calls["DailyPicksAnswer"][0]["messages"]
    assert "Wants more of: Jazz." in messages[1]["content"] and messages[2]["content"].startswith("Today is ")
    assert messages[-1]["content"].startswith("Choose up to 3 events this student would be most glad")


def test_the_question_channel_reads_the_written_profiles_positive_query(client, auth, ingest, gateway):
    jazz, film, chess = ingest(make_event("Jazz quartet", hours=26), make_event("Film night", hours=27),
                               make_event("Chess club", hours=28))
    with db.connect() as conn:
        rag.run(conn, Gateway().client(), event_ids=[jazz, film, chess])
    TASTE.update({"Chess club": 2.0})
    QUERY["text"] = "jazz quartet"
    fake = gateway(pick=1)
    body = post(client, auth, count=1)
    assert [e["input"] for e in fake.calls["embeddings"]] == [["jazz quartet"]]
    assert shown_titles(fake.calls["DailyPicksAnswer"][0])[:2] == ["Chess club", "Jazz quartet"]
    assert ids_of(body) == [chess]
    # No positive content (a newcomer): no retrieval at all, the taste channel alone.
    QUERY["text"] = ""
    fake = gateway()
    post(client, auth, refresh=True)
    assert fake.calls["embeddings"] == []


def test_a_new_account_with_no_profile_still_gets_picks(client, auth, ingest, gateway):
    PERSONALIZED["value"] = False
    gateway()
    ingest(make_event("Jazz brunch"))
    body = post(client, auth)
    assert body["personalized"] is False and len(body["picks"]) == 1


# --- one set a day, re-checked on every read ----------------------------------------------------

def test_get_never_calls_the_model_and_says_none_until_a_set_is_made(client, auth, ingest, gateway):
    fake = gateway()
    ingest(make_event("Jazz brunch"))
    body = get(client, auth)
    assert body == {"status": "none", "mode": None, "seen": False, "personalized": True,
                    "for_day": today().isoformat(), "generated_at": None, "refreshes_left": 3, "picks": []}
    assert fake.calls == {}


def test_the_days_set_is_served_again_and_rechecked(client, auth, ingest, gateway):
    fake = gateway()
    first, second, third = ingest(make_event("Jazz brunch", hours=26), make_event("Film night", hours=27),
                                  make_event("Chess club", hours=28))
    made = post(client, auth)
    assert ids_of(made) == [first, second, third]
    assert ids_of(post(client, auth, count=2)) == [first, second]
    assert len(fake.calls["DailyPicksAnswer"]) == 1, "the day's set, not a new call"

    assert client.post(f"/events/{first}/rsvp", json={"status": "going"}, headers=auth).status_code == 204
    assert client.post(f"/events/{second}/interaction", json={"action": "dislike"}, headers=auth).status_code == 204
    assert ids_of(get(client, auth)) == [third]
    again = post(client, auth)
    assert ids_of(again) == [third] and again["generated_at"] == made["generated_at"]
    with db.connect() as conn:  # the third has started since
        conn.execute("UPDATE events SET start_time = now() - interval '5 minutes' WHERE id = %s", (third,))
    assert get(client, auth)["picks"] == [] and get(client, auth)["status"] == "ready"
    assert len(fake.calls["DailyPicksAnswer"]) == 1


def test_seen_is_idempotent_and_survives_a_remade_set(client, auth, ingest, gateway):
    gateway()
    ingest(make_event("Jazz brunch", hours=26), make_event("Film night", hours=27))
    assert client.post("/me/picks/seen", headers=auth).status_code == 204
    with db.connect() as conn:
        first_seen = conn.execute("SELECT seen_at, mode, picks FROM scout_picks WHERE user_id = %s AND for_day = %s",
                                  (me(client, auth), today())).fetchone()
    assert first_seen["mode"] is None and first_seen["picks"] == []
    # Seen before any picks: the row says so and GET still has nothing ready to show.
    body = get(client, auth)
    assert body["seen"] is True and body["status"] == "none" and body["mode"] is None
    assert client.post("/me/picks/seen", headers=auth).status_code == 204
    made = post(client, auth)
    assert made["seen"] is True and made["status"] == "ready" and len(made["picks"]) == 2
    remade = post(client, auth, refresh=True)
    assert remade["seen"] is True
    with db.connect() as conn:
        row = conn.execute("SELECT seen_at FROM scout_picks WHERE user_id = %s AND for_day = %s",
                           (me(client, auth), today())).fetchone()
    assert row["seen_at"] == first_seen["seen_at"], "the first time is the one kept"


def test_three_refreshes_a_day_each_with_new_events(client, auth, ingest, gateway):
    fake = gateway(pick=1)
    events = ingest(*[make_event(f"Event {i}", hours=26 + i) for i in range(6)])
    seen = set(ids_of(post(client, auth, count=1)))
    for left in (2, 1, 0):
        body = post(client, auth, count=1, refresh=True)
        assert body["refreshes_left"] == left and body["mode"] == "ai"
        assert not set(ids_of(body)) & seen, "a refresh never repeats today's picks"
        seen |= set(ids_of(body))
    assert len(seen) == 4 and seen <= set(events)
    response = client.post("/me/picks", json={"count": 1, "refresh": True}, headers=auth)
    assert response.status_code == 429 and "tomorrow" in response.json()["detail"]
    assert len(fake.calls["DailyPicksAnswer"]) == 4
    assert get(client, auth)["refreshes_left"] == 0


def test_without_a_model_the_feed_top_is_returned_and_not_stored(client, auth, ingest, gateway):
    fake = gateway(mode="stub")
    jazz, film, chess, quiet = ingest(make_event("Jazz brunch", hours=29), make_event("Film night", hours=28),
                                      make_event("Chess club", hours=27), make_event("Quiet hours", hours=26))
    TASTE.update({"Jazz brunch": 2.0, "Film night": 1.0})
    body = post(client, auth)
    assert body["status"] == "ready" and body["mode"] == "fallback" and body["generated_at"] is None
    assert ids_of(body) == [jazz, film, quiet]
    assert [(p["via"], p["why"]) for p in body["picks"]] == [
        ("taste", "You like Jazz brunch"), ("taste", "You like Film night"), ("taste", assistant.WHY_SOON)]
    assert fake.calls == {}
    assert get(client, auth)["status"] == "none", "a fallback is never stored: the next visit asks the model"
    # A failed composer is the same fallback.
    fake = gateway(chat_status=502)
    body = post(client, auth)
    assert body["mode"] == "fallback" and len(fake.calls["DailyPicksAnswer"]) == 1
    assert get(client, auth)["status"] == "none"


def test_scouts_old_rows_still_read_and_are_remade_on_post(client, auth, ingest, gateway):
    fake = gateway(pick=1)
    old, new = ingest(make_event("Jazz brunch", hours=26), make_event("Film night", hours=27))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO scout_picks (user_id, for_day, requested, candidates, picks, profile_hash, model, usage,"
            " generated_at, mode) VALUES (%s, %s, 5, 9, %s, 'abc', 'm', %s, now(), 'ai')",
            (me(client, auth), today(), Jsonb([{"event_id": old, "reason": "Because jazz."}]), Jsonb({})))
    body = get(client, auth)
    assert body["status"] == "ready" and body["picks"][0]["why"] == "Because jazz."
    assert body["picks"][0]["via"] == "taste" and ids_of(body) == [old]
    # Made by an older prompt (no prompt_version stored): POST makes a new set.
    remade = post(client, auth, count=1)
    assert len(fake.calls["DailyPicksAnswer"]) == 1 and remade["refreshes_left"] == 3
    with db.connect() as conn:
        row = conn.execute("SELECT usage, picks FROM scout_picks WHERE user_id = %s AND for_day = %s",
                           (me(client, auth), today())).fetchone()
    assert row["usage"]["prompt_version"] == assistant.PROMPT_VERSION and "why" in row["picks"][0]


def test_the_two_days_before_are_not_picked_again(client, auth, ingest, gateway):
    fake = gateway()
    yesterday, older, fresh = ingest(make_event("Jazz brunch", hours=26), make_event("Film night", hours=27),
                                     make_event("Chess club", hours=28))
    with db.connect() as conn:
        for days_ago, event_id in ((1, yesterday), (3, older)):
            conn.execute("INSERT INTO scout_picks (user_id, for_day, picks, generated_at, mode) "
                         "VALUES (%s, %s, %s, now(), 'ai')",
                         (me(client, auth), today() - timedelta(days=days_ago),
                          Jsonb([{"event_id": event_id, "why": "x", "via": "taste"}])))
    post(client, auth)
    assert shown_titles(fake.calls["DailyPicksAnswer"][0]) == ["Film night", "Chess club"]


def test_the_day_is_the_new_york_day():
    late = datetime(2026, 11, 19, 3, 30, tzinfo=timezone.utc)  # 10:30 PM on Nov 18 in Boston
    with db.connect() as conn:
        user = conn.execute("INSERT INTO users (email, username, password_hash) VALUES (%s, %s, 'x') RETURNING id",
                            (f"{PREFIX}@example.com", f"d{uuid.uuid4().hex[:10]}")).fetchone()["id"]
        assistant.mark_seen(conn, user, now=late)
        days = [r["for_day"] for r in conn.execute("SELECT for_day FROM scout_picks WHERE user_id = %s",
                                                   (user,)).fetchall()]
        assert assistant.get_daily_picks(conn, user, now=late)["for_day"] == "2026-11-18"
        conn.execute("DELETE FROM users WHERE id = %s", (user,))
    assert days == [date(2026, 11, 18)]


def test_requests_are_checked(client, auth, gateway):
    gateway()
    for body in ({"count": 0}, {"count": 4}, {"count": 1, "extra": True}, {"refresh": "maybe"}):
        assert client.post("/me/picks", json=body, headers=auth).status_code == 422, body
    assert client.post("/me/picks", headers=auth).status_code == 200, "no body means three, no refresh"
    for method, path in (("get", "/me/picks"), ("post", "/me/picks"), ("post", "/me/picks/seen")):
        assert getattr(client, method)(path).status_code == 401


def copy_of(event, **changes):
    """Another listing of the same event: its own id, the same start to the second."""
    return {**event, "external_id": f"{PREFIX}-{uuid.uuid4().hex[:10]}", **changes}


def test_another_listing_of_a_decided_or_picked_event_is_never_picked(client, auth, ingest, gateway):
    """Seen in review: "Get 3 more" offered "Ashes and Diamonds" seconds after I'll go on
    its other listing (the Gazette lists it as a single row and as a series row)."""
    fake = gateway(pick=1)
    film, chess, quiz = make_event("Ashes and Diamonds", hours=30), make_event("Chess club", hours=40), \
        make_event("Pub quiz", hours=45)
    going, film_twin, quiz_id, quiz_twin, chess_id, chess_twin, jazz = ingest(
        film, copy_of(film, title="ASHES AND DIAMONDS"), quiz, copy_of(quiz, source_id="harvard_hks"),
        chess, copy_of(chess, source_id="harvard_hks"), make_event("Jazz brunch", hours=50))
    assert client.post(f"/events/{going}/rsvp", json={"status": "going"}, headers=auth).status_code == 204
    assert client.post(f"/events/{quiz_id}/interaction", json={"action": "dislike"}, headers=auth).status_code == 204
    TASTE.update({"Chess club": 3.0})
    body = post(client, auth, count=1)
    assert shown_titles(fake.calls["DailyPicksAnswer"][0]) == ["Chess club", "Jazz brunch"]
    assert ids_of(body) == [chess_id]
    # "Get 3 more" never offers the other listing of what it picked earlier today.
    again = post(client, auth, count=1, refresh=True)
    assert shown_titles(fake.calls["DailyPicksAnswer"][1]) == ["Jazz brunch"] and ids_of(again) == [jazz]


def test_a_stored_pick_goes_once_another_listing_of_it_is_decided(client, auth, ingest, gateway):
    gateway(pick=1)
    jazz = make_event("Jazz brunch", hours=30)
    first, second = ingest(jazz, copy_of(jazz, source_id="harvard_hks"))
    assert ids_of(post(client, auth, count=1)) == [first]
    assert client.post(f"/events/{second}/rsvp", json={"status": "going"}, headers=auth).status_code == 204
    assert get(client, auth)["picks"] == [] and post(client, auth)["picks"] == []


# --- review round 2: fewer, stronger picks ---------------------------------------------------------

def test_the_picks_leave_out_weak_ones_and_reach_two_weeks_for_a_strong_match(client, auth, ingest, gateway,
                                                                              monkeypatch):
    """Seen in review: a film student whose week's films were all decided got a library tour
    and an architecture lecture (scored below zero) "matching your interest in cultural
    topics", while his best films started eight to eleven days out."""
    def scored(conn, user_id, rows, now=None):
        out = [{**row, "score": TASTE.get(row["title"], 0.0), "match_score": TASTE.get(row["title"], 0.0),
                "reasons": [], "reason": None} for row in rows]
        return sorted(out, key=lambda r: (-r["score"], r["start_time"], r["id"]))
    monkeypatch.setattr(ranking, "score_rows", scored)
    fake = gateway()
    ingest(make_event("Library tour", hours=30), make_event("Architecture talk", hours=40),
           make_event("Man of Marble", hours=24 * 9), make_event("Promised Land", hours=24 * 10),
           make_event("Next month's film", hours=24 * 20))
    TASTE.update({"Library tour": 0.1, "Architecture talk": -0.08, "Man of Marble": 1.0, "Promised Land": 0.9,
                  "Next month's film": 1.0})
    post(client, auth)
    assert shown_titles(fake.calls["DailyPicksAnswer"][0]) == ["Man of Marble", "Promised Land", "Library tour"]
    assert "rather than a weak one or a stretched reason" in assistant.PICKS_PROMPT
    assert "Fewer only when fewer clearly suit them." in fake.calls["DailyPicksAnswer"][0]["messages"][-1]["content"]
    # With a strong match this week, the week is enough.
    TASTE.update({"Jazz night": 1.5, "Ashes and Diamonds": 1.4})
    ingest(make_event("Jazz night", hours=50), make_event("Ashes and Diamonds", hours=24 * 11))
    fake = gateway()
    post(client, auth, refresh=True)
    assert shown_titles(fake.calls["DailyPicksAnswer"][0]) == ["Jazz night"], "not the film eleven days out"
