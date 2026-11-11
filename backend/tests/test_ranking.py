"""Pecking Order in the feed: the stored totals follow every write, and the feed follows
the totals.

Needs Postgres like the rest of the suite. Events get their keywords written straight
into event_keywords, where the classifier would have put them. Taxonomy slugs share
the bag since the engagement work (docs/decisions/0006-engagement-signals.md), but the
events here are inserted directly, skipping the tagger, so they carry none and the
keyword assertions stay exact.
"""
import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, ranking

# One prefix per test run: leftovers never collide, and the teardown can find them.
PREFIX = f"t{uuid.uuid4().hex[:6]}-"


def make_event(days_from_now: float) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    return {
        "source_id": "test_source",
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Test event",
        "start_time": start.isoformat(),
        "end_time": (start + timedelta(hours=1)).isoformat(),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }


@pytest.fixture
def events():
    """events(days_from_now, *keywords) inserts one event carrying those keywords and
    returns its id; `events.ids` lists them all. Everything is removed afterwards.
    The suite runs against the dev database, which has events of its own, so the
    feed assertions below look only at this test's events, in the order served."""
    ids = []

    def _make(days_from_now, *keywords):
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, make_event(days_from_now))
            for word in keywords:
                slug = PREFIX + word
                conn.execute("INSERT INTO keywords (slug, label) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
                             (slug, word))
                conn.execute("INSERT INTO event_keywords (event_id, keyword_slug, set_by) VALUES (%s, %s, 'llm')",
                             (event_id, slug))
        ids.append(event_id)
        return event_id

    _make.ids = ids
    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))   # no cascade on this one
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))                # rsvps and keywords cascade
        conn.execute("DELETE FROM keywords WHERE slug LIKE %s", (PREFIX + "%",))


@pytest.fixture
def other_auth(client):
    email = f"other-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def feed_cards(client, auth, **params):
    """Every card of the feed. sort=soonest pages (follow next_cursor to the end), the
    ranked feed is one response."""
    cards, cursor = [], None
    while True:
        query = dict(params)
        if params.get("sort") == "soonest":
            query["limit"] = 100
        if cursor:
            query["cursor"] = cursor
        body = client.get("/feed", headers=auth, params=query).json()
        cards += body["events"]
        cursor = body["next_cursor"]
        if cursor is None:
            return cards


def feed_ids(client, auth, events, **params):
    """This test's events, in the order the feed serves them."""
    mine = set(events.ids)
    return [c["id"] for c in feed_cards(client, auth, **params) if c["id"] in mine]


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def totals(uid):
    with db.connect() as conn:
        return ranking.load_totals(conn, uid)


def taste(uid, word):
    with db.connect() as conn:
        return ranking.tastes_for(conn, uid)(PREFIX + word)


def check(uid):
    with db.connect() as conn:
        return ranking.check(conn, uid)


def test_new_user_sees_soonest_first_either_way(client, auth, events):
    c = events(3, "jazz")
    a = events(1, "career-fair")
    b = events(2, "lecture")
    assert feed_ids(client, auth, events) == [a, b, c]
    assert feed_ids(client, auth, events, sort="soonest") == [a, b, c]
    assert totals(user_id(client, auth)).tags == {}


def test_going_to_jazz_lifts_jazz_and_sinks_career_fairs(client, auth, events):
    a = events(1, "career-fair")
    b = events(2, "lecture")
    c = events(3, "jazz")
    jazz_nights = [events(d, "jazz") for d in (5, 6, 7)]
    fairs = [events(d, "career-fair") for d in (8, 9)]
    for e in jazz_nights:
        assert client.post(f"/events/{e}/rsvp", headers=auth).status_code == 204
    for e in fairs:
        assert client.post(f"/events/{e}/interaction", json={"action": "dislike"}, headers=auth).status_code == 204

    # Jazz first, soonest among them; the neutral lecture; the career fair last.
    # The two disliked fairs are hidden from the feed altogether, as before.
    assert feed_ids(client, auth, events) == [c, *jazz_nights, b, a]
    assert feed_ids(client, auth, events, sort="soonest") == [a, b, c, *jazz_nights]

    uid = user_id(client, auth)
    assert taste(uid, "jazz") > 0 > taste(uid, "career-fair")
    assert taste(uid, "lecture") == 0
    assert math.isclose(totals(uid).tags[PREFIX + "jazz"].D, 3.0, rel_tol=1e-6)   # three goings, just now
    assert check(uid)["ok"]


def test_the_order_is_this_users_alone(client, auth, other_auth, events):
    a = events(1, "career-fair")
    c = events(2, "jazz")
    for d in (5, 6, 7):
        client.post(f"/events/{events(d, 'jazz')}/rsvp", headers=auth)
    assert feed_ids(client, auth, events)[0] == c
    assert feed_ids(client, other_auth, events)[0] == a


def test_cancelling_an_rsvp_takes_its_weight_back(client, auth, events):
    a = events(1, "career-fair")
    c = events(3, "jazz")
    client.post(f"/events/{c}/rsvp", headers=auth)
    assert feed_ids(client, auth, events) == [c, a]
    assert client.delete(f"/events/{c}/rsvp", headers=auth).status_code == 204
    assert feed_ids(client, auth, events) == [a, c]
    uid = user_id(client, auth)
    assert math.isclose(totals(uid).W, 0.0, abs_tol=1e-9)
    assert check(uid)["ok"]


def test_heart_then_dislike_then_skip(client, auth, events):
    e = events(2, "jazz")
    uid = user_id(client, auth)
    client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth)
    assert taste(uid, "jazz") > 0                                    # the heart is "interested"
    client.post(f"/events/{e}/interaction", json={"action": "dislike"}, headers=auth)
    assert taste(uid, "jazz") < 0 and e not in feed_ids(client, auth, events)
    client.post(f"/events/{e}/interaction", json={"action": "skip"}, headers=auth)
    assert taste(uid, "jazz") == 0 and e in feed_ids(client, auth, events)    # no signal left, event back
    assert math.isclose(totals(uid).W, 0.0, abs_tol=1e-9)
    assert check(uid)["ok"]


def test_a_failed_totals_update_never_loses_the_action(client, auth, events, monkeypatch):
    e = events(1, "jazz")
    uid = user_id(client, auth)

    def boom(*_args, **_kwargs):
        raise RuntimeError("totals exploded")

    monkeypatch.setattr(ranking, "record_change", boom)
    assert client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth).status_code == 204
    with db.connect() as conn:
        row = conn.execute("SELECT action FROM interactions WHERE user_id = %s AND event_id = %s", (uid, e)).fetchone()
    assert row["action"] == "like"                                    # the write landed
    monkeypatch.undo()
    assert not check(uid)["ok"]                                       # the cache is behind
    with db.connect() as conn:
        ranking.rebuild(conn, uid)
    assert check(uid)["ok"] and taste(uid, "jazz") > 0                # and a rebuild repairs it


def test_command_line(client, auth, events, capsys):
    e = events(2, "jazz")
    client.post(f"/events/{e}/rsvp", headers=auth)
    uid = user_id(client, auth)
    assert ranking.main(["--rebuild", "--user", str(uid)]) == 0
    assert ranking.main(["--check", "--user", str(uid)]) == 0
    assert ranking.main(["--show", "--user", str(uid)]) == 0
    assert PREFIX + "jazz" in capsys.readouterr().out
