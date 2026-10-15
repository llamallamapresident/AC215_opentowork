"""Cursor paging on /feed.

The properties that matter: every event appears exactly once across the pages,
the order is stable, and paging survives the underlying set changing between
requests -- which is the whole reason for keyset paging over OFFSET.
"""
import pytest

from app import cursor as cursor_codec
from app import db


def page(client, auth, **params):
    response = client.get("/feed", headers=auth, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def walk(client, auth, limit):
    """Follow next_cursor to the end, returning every id in order."""
    ids, cursor, guard = [], None, 0
    while True:
        guard += 1
        assert guard < 50, "next_cursor never went null; paging does not terminate"
        body = page(client, auth, limit=limit, **({"cursor": cursor} if cursor else {}))
        ids.extend(e["id"] for e in body["events"])
        cursor = body["next_cursor"]
        if cursor is None:
            return ids


def test_limit_is_respected(client, auth):
    assert len(page(client, auth, limit=5)["events"]) == 5


def test_a_full_page_offers_a_cursor_and_the_last_page_does_not(client, auth):
    first = page(client, auth, limit=5)
    assert first["next_cursor"] is not None
    assert page(client, auth, limit=100)["next_cursor"] is None, "everything fits, so there is no next page"


def test_paging_visits_every_event_exactly_once(client, auth):
    everything = [e["id"] for e in page(client, auth, limit=100)["events"]]
    assert walk(client, auth, limit=3) == everything
    assert len(set(everything)) == len(everything), "no duplicates"


@pytest.mark.parametrize("limit", [1, 2, 7, 100])
def test_the_page_size_does_not_change_what_you_see(client, auth, limit):
    assert walk(client, auth, limit=limit) == walk(client, auth, limit=100)


def test_the_cursor_row_is_not_repeated_on_the_next_page(client, auth):
    first = page(client, auth, limit=4)
    second = page(client, auth, limit=4, cursor=first["next_cursor"])
    assert set(e["id"] for e in first["events"]).isdisjoint(e["id"] for e in second["events"])


def test_an_event_added_mid_walk_does_not_shift_the_rows_already_passed(client, auth):
    """The OFFSET failure mode. With OFFSET, inserting an event that sorts
    early pushes every later row down by one, so the next page skips one."""
    first = page(client, auth, limit=5)
    seen = [e["id"] for e in first["events"]]

    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO events (source_id, external_id, source_url, title,
                                start_time, extracted_at)
            VALUES ('test', 'paging-probe', 'https://example.com/probe',
                    'Probe event inserted mid-walk',
                    now() + interval '1 minute', now())
            ON CONFLICT (source_id, external_id) DO NOTHING
            """
        )
    try:
        second = page(client, auth, limit=5, cursor=first["next_cursor"])
        assert set(seen).isdisjoint(e["id"] for e in second["events"]), "a page was skipped or repeated"
    finally:
        with db.connect() as conn:
            conn.execute("DELETE FROM events WHERE source_id = 'test' AND external_id = 'paging-probe'")


@pytest.mark.parametrize("bad", ["not-base64!!", "YWJj", "", "e30"])
def test_a_malformed_cursor_is_422_not_500(client, auth, bad):
    assert client.get("/feed", headers=auth, params={"cursor": bad}).status_code == 422


@pytest.mark.parametrize("limit", [0, -1, 101, "many"])
def test_an_out_of_range_limit_is_422(client, auth, limit):
    assert client.get("/feed", headers=auth, params={"limit": limit}).status_code == 422


def test_the_cursor_is_opaque_but_round_trips(client, auth):
    """Clients must treat it as opaque; the backend still has to decode its own."""
    body = page(client, auth, limit=3)
    start_time, event_id = cursor_codec.decode(body["next_cursor"])
    assert event_id == body["events"][-1]["id"]
    assert start_time.isoformat() == body["events"][-1]["start_time"]


def test_a_disliked_event_stays_out_across_pages(client, auth):
    everything = [e["id"] for e in page(client, auth, limit=100)["events"]]
    target = everything[1]
    assert client.post(f"/events/{target}/interaction", json={"action": "dislike"}, headers=auth).status_code == 204
    assert target not in walk(client, auth, limit=2)
