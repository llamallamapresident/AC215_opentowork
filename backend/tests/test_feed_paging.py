"""Cursor paging on /feed?sort=soonest.

The properties that matter: every event appears exactly once across the pages,
the order is stable, and paging survives the underlying set changing between
requests -- which is the whole reason for keyset paging over OFFSET.

The ranked feed (sort=recommended, the default) is one response with no cursor,
because a score has no stable cursor: it moves as the user acts.

Each test makes its own events, running since the first minutes of 2000 and
ending tomorrow, so they are the front of the soonest-first feed whatever else
the database holds, and the properties are checked there.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import cursor as cursor_codec
from app import db

N = 25  # more than the default page of 20, so the default limit is exercised too
SINCE = datetime(2000, 1, 1, tzinfo=timezone.utc)


def _event(external_id: str, start: datetime) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "source_id": "test_paging",
        "external_id": external_id,
        "source_url": "https://example.edu/paging",
        "title": f"Paging test {external_id}",
        "start_time": start.isoformat(),
        "end_time": (now + timedelta(days=1)).isoformat(),
        "extracted_at": now.isoformat(),
    }


@pytest.fixture
def own():
    """This test's N events, in feed order, removed afterwards."""
    run = uuid.uuid4().hex[:8]
    ids = []
    with db.connect() as conn:
        for i in range(N):
            event_id, _ = db.upsert_event_with_id(conn, _event(f"{run}-{i}", SINCE + timedelta(minutes=i)))
            ids.append(event_id)
    yield ids
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))


def page(client, auth, **params):
    response = client.get("/feed", headers=auth, params={"sort": "soonest", **params})
    assert response.status_code == 200, response.text
    return response.json()


def walk(client, auth, limit, first=None):
    """Follow next_cursor, returning the ids in order: to the end, or only the first
    `first` of them (the front of the feed, where the test's own events are)."""
    ids, cursor, guard = [], None, 0
    while True:
        guard += 1
        assert guard < 2000, "next_cursor never went null; paging does not terminate"
        body = page(client, auth, limit=limit, **({"cursor": cursor} if cursor else {}))
        ids.extend(e["id"] for e in body["events"])
        cursor = body["next_cursor"]
        if cursor is None or (first is not None and len(ids) >= first):
            return ids if first is None else ids[:first]


def test_limit_is_respected(client, auth, own):
    assert len(page(client, auth, limit=5)["events"]) == 5
    assert len(page(client, auth)["events"]) == 20, "the default page"


def test_a_full_page_offers_a_cursor_and_the_last_page_does_not(client, auth, own):
    assert page(client, auth, limit=5)["next_cursor"] is not None
    everything = walk(client, auth, limit=100)  # returns only once next_cursor is null
    assert set(own) <= set(everything)


def test_paging_visits_every_event_exactly_once(client, auth, own):
    assert walk(client, auth, limit=3, first=N) == own
    everything = walk(client, auth, limit=100)
    assert len(set(everything)) == len(everything), "no duplicates"


@pytest.mark.parametrize("limit", [1, 2, 7, 100])
def test_the_page_size_does_not_change_what_you_see(client, auth, own, limit):
    assert walk(client, auth, limit=limit, first=N) == own


def test_the_cursor_row_is_not_repeated_on_the_next_page(client, auth, own):
    first = page(client, auth, limit=4)
    second = page(client, auth, limit=4, cursor=first["next_cursor"])
    assert [e["id"] for e in first["events"]] == own[:4]
    assert [e["id"] for e in second["events"]] == own[4:8]


def test_an_event_added_mid_walk_does_not_shift_the_rows_already_passed(client, auth, own):
    """The OFFSET failure mode. With OFFSET, inserting an event that sorts
    early pushes every later row down by one, so the next page repeats one."""
    first = page(client, auth, limit=5)
    with db.connect() as conn:
        probe, _ = db.upsert_event_with_id(conn, _event(f"probe-{uuid.uuid4().hex[:8]}", SINCE - timedelta(days=1)))
    try:
        second = page(client, auth, limit=5, cursor=first["next_cursor"])
        assert [e["id"] for e in second["events"]] == own[5:10], "a page was skipped or repeated"
    finally:
        with db.connect() as conn:
            conn.execute("DELETE FROM events WHERE id = %s", (probe,))


@pytest.mark.parametrize("bad", ["not-base64!!", "YWJj", "", "e30"])
def test_a_malformed_cursor_is_422_not_500(client, auth, bad):
    assert client.get("/feed", headers=auth, params={"sort": "soonest", "cursor": bad}).status_code == 422


@pytest.mark.parametrize("limit", [0, -1, 101, "many"])
def test_an_out_of_range_limit_is_422(client, auth, limit):
    assert client.get("/feed", headers=auth, params={"sort": "soonest", "limit": limit}).status_code == 422


def test_the_cursor_is_opaque_but_round_trips(client, auth, own):
    """Clients must treat it as opaque; the backend still has to decode its own."""
    body = page(client, auth, limit=3)
    start_time, event_id = cursor_codec.decode(body["next_cursor"])
    assert event_id == body["events"][-1]["id"] == own[2]
    assert start_time == datetime.fromisoformat(body["events"][-1]["start_time"])


def test_a_disliked_event_stays_out_across_pages(client, auth, own):
    target = own[1]
    assert client.post(f"/events/{target}/interaction", json={"action": "dislike"}, headers=auth).status_code == 204
    assert walk(client, auth, limit=2, first=N - 1) == own[:1] + own[2:]


def test_the_ranked_feed_is_one_response_with_every_event(client, auth, own):
    """No cursor through a ranking: the default feed returns every candidate at once,
    so the deck never loses events past a first page."""
    body = client.get("/feed", headers=auth).json()
    assert body["next_cursor"] is None and body["personalized"] is False
    assert set(own) <= {e["id"] for e in body["events"]}
    assert all(isinstance(e["score"], float) and e["match"] is None for e in body["events"])


def test_a_page_says_whether_the_user_is_personalized_and_carries_no_scores(client, auth, own):
    """Scores and tiers belong to the ranked order; the plain clock order has none."""
    body = page(client, auth, limit=5)
    assert body["personalized"] is False
    assert all(e["score"] is None and e["match"] is None and e["reasons"] == [] for e in body["events"])
    client.post(f"/events/{own[0]}/interaction", json={"action": "like"}, headers=auth)
    assert page(client, auth, limit=5)["personalized"] is True
