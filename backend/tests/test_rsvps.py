"""RSVPs (each user's private list) and the per-user feed."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db


def make_event(days_from_now: float, **overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    event = {
        "source_id": "test_source",
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Test event",
        "start_time": start.isoformat(),
        "end_time": (start + timedelta(hours=1)).isoformat(),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }
    event.update(overrides)
    return event


@pytest.fixture
def make_events():
    """Insert events for one test and delete them afterwards, so test rows never
    show up in the app's feed when the suite runs against the dev database."""
    ids = []

    def _make(*days_from_now):
        with db.connect() as conn:
            for days in days_from_now:
                event = make_event(days)
                db.upsert_event(conn, event)
                row = conn.execute(
                    "SELECT id FROM events WHERE source_id = %s AND external_id = %s",
                    (event["source_id"], event["external_id"]),
                ).fetchone()
                ids.append(row["id"])
        return ids[-len(days_from_now):]

    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))


@pytest.fixture
def other_auth(client):
    email = f"other-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def feed_status(client, auth, event_id):
    """The event's rsvp_status in the feed, or None if the feed does not include it."""
    cards = client.get("/feed", headers=auth).json()["events"]
    return next((c["rsvp_status"] for c in cards if c["id"] == event_id), None)


def my_list(client, auth):
    return [(c["id"], c["rsvp_status"]) for c in client.get("/me/rsvps", headers=auth).json()]


# --- RSVPs -------------------------------------------------------------------

def test_rsvp_defaults_to_going(client, auth, make_events):
    (event,) = make_events(1)
    assert client.post(f"/events/{event}/rsvp", headers=auth).status_code == 204
    assert my_list(client, auth) == [(event, "going")]


def test_might_go_then_must_go_keeps_one_entry(client, auth, make_events):
    (event,) = make_events(1)
    client.post(f"/events/{event}/rsvp", json={"status": "interested"}, headers=auth)
    assert my_list(client, auth) == [(event, "interested")]
    client.post(f"/events/{event}/rsvp", json={"status": "going"}, headers=auth)
    assert my_list(client, auth) == [(event, "going")]


def test_delete_removes_and_is_idempotent(client, auth, make_events):
    (event,) = make_events(1)
    client.post(f"/events/{event}/rsvp", headers=auth)
    assert client.delete(f"/events/{event}/rsvp", headers=auth).status_code == 204
    assert my_list(client, auth) == []
    assert client.delete(f"/events/{event}/rsvp", headers=auth).status_code == 204


def test_my_list_is_soonest_first_and_skips_past_events(client, auth, make_events):
    later, past, sooner = make_events(5, -2, 1)
    for event in (later, past, sooner):
        client.post(f"/events/{event}/rsvp", headers=auth)
    assert [event for event, _ in my_list(client, auth)] == [sooner, later]


def test_lists_are_per_user(client, auth, other_auth, make_events):
    (event,) = make_events(1)
    client.post(f"/events/{event}/rsvp", headers=auth)
    assert my_list(client, other_auth) == []
    assert feed_status(client, other_auth, event) == "none"


def test_unknown_event_is_404(client, auth):
    assert client.post("/events/999999999/rsvp", headers=auth).status_code == 404
    assert client.delete("/events/999999999/rsvp", headers=auth).status_code == 404


def test_bad_status_is_422(client, auth, make_events):
    (event,) = make_events(1)
    response = client.post(f"/events/{event}/rsvp", json={"status": "maybe"}, headers=auth)
    assert response.status_code == 422


def test_rsvp_routes_need_a_token_even_with_the_shim(client, make_events):
    (event,) = make_events(1)
    assert client.post(f"/events/{event}/rsvp").status_code == 401
    assert client.delete(f"/events/{event}/rsvp").status_code == 401
    assert client.get("/me/rsvps").status_code == 401


# --- the feed ----------------------------------------------------------------

def test_feed_shows_the_users_rsvp_status(client, auth, make_events):
    going, maybe, untouched = make_events(1, 2, 3)
    client.post(f"/events/{going}/rsvp", json={"status": "going"}, headers=auth)
    client.post(f"/events/{maybe}/rsvp", json={"status": "interested"}, headers=auth)
    assert feed_status(client, auth, going) == "going"
    assert feed_status(client, auth, maybe) == "interested"
    assert feed_status(client, auth, untouched) == "none"


def test_feed_cards_carry_source_link_tags_and_address(client, auth, make_events):
    (event,) = make_events(1)
    card = next(e for e in client.get("/feed", headers=auth).json()["events"] if e["id"] == event)
    assert card["source_url"] == "https://example.edu/events/test"
    assert card["tags"] == []
    assert "location_address" in card


def test_feed_hides_events_the_user_disliked(client, auth, other_auth, make_events):
    (event,) = make_events(1)
    client.post(f"/events/{event}/interaction", json={"action": "dislike"}, headers=auth)
    assert feed_status(client, auth, event) is None
    assert feed_status(client, other_auth, event) == "none", "one user's dislike hides nothing for others"


def test_undoing_a_dislike_brings_the_event_back(client, auth, make_events):
    (event,) = make_events(1)
    client.post(f"/events/{event}/interaction", json={"action": "dislike"}, headers=auth)
    assert feed_status(client, auth, event) is None
    client.post(f"/events/{event}/interaction", json={"action": "skip"}, headers=auth)
    assert feed_status(client, auth, event) == "none", "the latest signal wins"
    client.post(f"/events/{event}/interaction", json={"action": "dislike"}, headers=auth)
    assert feed_status(client, auth, event) is None


def test_feed_skips_events_that_are_over(client, auth, make_events):
    past, in_progress = make_events(-3, -1 / 48)  # in_progress started 30 minutes ago, ends in 30
    assert feed_status(client, auth, past) is None
    assert feed_status(client, auth, in_progress) == "none"


def test_feed_is_soonest_first(client, auth, make_events):
    later, sooner = make_events(4, 2)
    ids = [c["id"] for c in client.get("/feed", headers=auth).json()["events"]]
    assert ids.index(sooner) < ids.index(later)


# --- I'm interested ------------------------------------------------------------

def feed_liked(client, auth, event_id):
    cards = client.get("/feed", headers=auth).json()["events"]
    return next(c["liked"] for c in cards if c["id"] == event_id)


def test_like_marks_interest_and_skip_withdraws_it(client, auth, other_auth, make_events):
    (event,) = make_events(1)
    assert feed_liked(client, auth, event) is False
    client.post(f"/events/{event}/interaction", json={"action": "like"}, headers=auth)
    assert feed_liked(client, auth, event) is True
    assert feed_liked(client, other_auth, event) is False, "one user's interest is theirs alone"
    client.post(f"/events/{event}/interaction", json={"action": "skip"}, headers=auth)
    assert feed_liked(client, auth, event) is False
    assert feed_status(client, auth, event) == "none", "a skip does not hide the event"


def test_my_list_carries_liked(client, auth, make_events):
    (event,) = make_events(1)
    client.post(f"/events/{event}/rsvp", headers=auth)
    client.post(f"/events/{event}/interaction", json={"action": "like"}, headers=auth)
    assert [c["liked"] for c in client.get("/me/rsvps", headers=auth).json()] == [True]


# --- the headcount on a card -------------------------------------------------

def card_for(client, headers, event_id):
    body = client.get("/feed", headers=headers).json()
    return next((e for e in body["events"] if e["id"] == event_id), None)


def register_another(client):
    """A second account with its own handle, and its auth header."""
    token = client.post("/auth/register", json={
        "email": f"other-{uuid.uuid4().hex[:12]}@example.com",
        "username": f"u{uuid.uuid4().hex[:11]}",
        "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_an_event_nobody_saved_has_a_count_of_zero(client, auth, make_events):
    (event_id,) = make_events(3)
    assert card_for(client, auth, event_id)["going_count"] == 0


def test_going_raises_the_count_and_includes_the_caller(client, auth, make_events):
    """It is the event's headcount, not a count of other people."""
    (event_id,) = make_events(3)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    assert card_for(client, auth, event_id)["going_count"] == 1


def test_interested_is_not_counted_as_going(client, auth, make_events):
    """A maybe is not attendance."""
    (event_id,) = make_events(3)
    client.post(f"/events/{event_id}/rsvp", json={"status": "interested"}, headers=auth)
    assert card_for(client, auth, event_id)["going_count"] == 0


def test_the_count_adds_up_across_users(client, auth, make_events):
    (event_id,) = make_events(3)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    for _ in range(2):
        other = register_another(client)
        client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=other)
    assert card_for(client, auth, event_id)["going_count"] == 3


def test_cancelling_lowers_the_count(client, auth, make_events):
    (event_id,) = make_events(3)
    other = register_another(client)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=other)
    client.delete(f"/events/{event_id}/rsvp", headers=auth)
    assert card_for(client, auth, event_id)["going_count"] == 1


def test_switching_going_to_interested_lowers_the_count(client, auth, make_events):
    (event_id,) = make_events(3)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    client.post(f"/events/{event_id}/rsvp", json={"status": "interested"}, headers=auth)
    assert card_for(client, auth, event_id)["going_count"] == 0


def test_the_count_is_the_same_for_everyone(client, auth, make_events):
    """A headcount is not per-user state: two people see the same number."""
    (event_id,) = make_events(3)
    other = register_another(client)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    assert card_for(client, auth, event_id)["going_count"] == 1
    assert card_for(client, other, event_id)["going_count"] == 1


def test_my_list_carries_the_count_too(client, auth, make_events):
    (event_id,) = make_events(3)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    saved = client.get("/me/rsvps", headers=auth).json()
    assert next(e for e in saved if e["id"] == event_id)["going_count"] == 1
