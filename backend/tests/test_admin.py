"""The admin role and the /admin routes: moderation, overrides, manual events, sources, users."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, main, security


def make_event(days_from_now: float, **overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    event = {
        "source_id": "test_source",
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Scraped title",
        "description": "Scraped description",
        "category": "academic",
        "start_time": start.isoformat(timespec="seconds"),
        "end_time": (start + timedelta(hours=1)).isoformat(timespec="seconds"),
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "confidence": 0.9,
    }
    event.update(overrides)
    return event


@pytest.fixture
def events():
    """Insert events for one test and delete them afterwards (including any the
    test created through POST /admin/events, which it registers with `track`)."""
    ids: list[int] = []
    records: dict[int, dict] = {}

    class Events:
        def make(self, *days_from_now, **overrides):
            out = []
            with db.connect() as conn:
                for days in days_from_now:
                    event = make_event(days, **overrides)
                    event_id = db.insert_event_returning_id(conn, event)
                    ids.append(event_id)
                    records[event_id] = event
                    out.append(event_id)
            return out

        def record(self, event_id):
            return records[event_id]

        def track(self, event_id):
            ids.append(event_id)

    yield Events()
    with db.connect() as conn:
        conn.execute("DELETE FROM rsvps WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("UPDATE events SET duplicate_of = NULL WHERE duplicate_of = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))


@pytest.fixture
def admin(client):
    """A fresh admin account. Returns (user_id, headers)."""
    email = f"admin-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    user_id = security.user_id_from_token(token)
    with db.connect() as conn:
        db.set_user_role(conn, user_id, "admin")
    return user_id, {"Authorization": f"Bearer {token}"}


def feed_card(client, auth, event_id):
    cards = client.get("/feed", headers=auth).json()["events"]
    return next((c for c in cards if c["id"] == event_id), None)


# --- who may call /admin ------------------------------------------------------

def test_admin_routes_need_a_token_and_the_admin_role(client, auth):
    for path in ("/admin/events", "/admin/sources", "/admin/users"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=auth).status_code == 403, path


def test_me_reports_the_role(client, auth, admin):
    assert client.get("/me", headers=auth).json()["role"] == "user"
    _, admin_auth = admin
    body = client.get("/me", headers=admin_auth).json()
    assert body["role"] == "admin" and "@" in body["email"] and isinstance(body["id"], int)


def test_admin_emails_promote_on_register_and_on_login(client, email, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_EMAILS", {email})
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["role"] == "admin"

    # An account that existed before it was listed is promoted the next time it logs in.
    other = f"later-{uuid.uuid4().hex[:8]}@example.com"
    token = client.post("/auth/register", json={"email": other, "username": other.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["role"] == "user"
    monkeypatch.setattr(main, "ADMIN_EMAILS", {email, other})
    token = client.post("/auth/login", json={"email": other, "username": other.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["role"] == "admin"


# --- listing ------------------------------------------------------------------

def test_list_filters_hidden_past_and_text(client, admin, events):
    _, auth = admin
    visible, past = events.make(1, -3)
    (hidden,) = events.make(2, title="Needle in the haystack")
    client.patch(f"/admin/events/{hidden}", json={"hidden": True}, headers=auth)

    def ids(**params):
        body = client.get("/admin/events", params={"limit": 200, **params}, headers=auth).json()
        return {e["id"] for e in body["events"]}, body["total"]

    listed, total = ids()
    assert {visible, hidden} <= listed and past not in listed, "upcoming by default, hidden included"
    assert total >= 2
    assert hidden not in ids(hidden=False)[0] and visible not in ids(hidden=True)[0]
    assert past in ids(include_past=True)[0]
    assert ids(q="needle")[0] == {hidden}
    assert ids(source_id="no_such_source")[0] == set()


def test_admin_event_carries_moderation_state_and_counts(client, auth, admin, events):
    _, admin_auth = admin
    (event,) = events.make(1)
    client.post(f"/events/{event}/rsvp", headers=auth)
    client.post(f"/events/{event}/interaction", json={"action": "like"}, headers=auth)
    body = client.get(f"/admin/events/{event}", headers=admin_auth).json()
    assert body["stats"] == {"likes": 1, "dislikes": 0, "rsvps": 1}
    assert body["hidden"] is False and body["duplicate_of"] is None and body["overrides"] == {}
    assert body["external_id"] == events.record(event)["external_id"]
    assert body["confidence"] == 0.9
    assert client.get("/admin/events/999999999", headers=admin_auth).status_code == 404


# --- overrides ----------------------------------------------------------------

def test_overrides_change_what_users_see_and_survive_reingest(client, auth, admin, events):
    _, admin_auth = admin
    (event,) = events.make(1)
    later = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds")

    response = client.put(f"/admin/events/{event}/overrides",
                          json={"title": "Fixed title", "start_time": later, "end_time": None},
                          headers=admin_auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "Fixed title" and body["end_time"] is None
    assert body["overrides"] == {"title": "Fixed title", "start_time": later, "end_time": None}
    assert body["scraped"]["title"] == "Scraped title", "the UI can show what the edit replaced"
    assert body["scraped"]["end_time"] is not None

    card = feed_card(client, auth, event)
    assert card["title"] == "Fixed title" and card["end_time"] is None
    assert card["start_time"].startswith(later[:16])

    # The extractor runs again and reposts the scraped values: the edit stays.
    with db.connect() as conn:
        assert db.upsert_event(conn, events.record(event)) is False
    assert feed_card(client, auth, event)["title"] == "Fixed title"

    # Clearing goes back to the scraped values.
    assert client.delete(f"/admin/events/{event}/overrides", headers=admin_auth).json()["overrides"] == {}
    card = feed_card(client, auth, event)
    assert card["title"] == "Scraped title" and card["end_time"] is not None


def test_overrides_obey_the_event_schema(client, admin, events):
    _, auth = admin
    (event,) = events.make(1)
    bad = [
        {"start_time": "next tuesday"},            # not a date-time
        {"title": ""},                             # minLength 1
        {"category": "sports"},                    # not in the enum
        {"image_url": "not a url"},                # format uri
        {"location_lat": 123.0},                   # maximum 90
        {"nonsense": "field"},                     # extra="forbid"
    ]
    for overrides in bad:
        response = client.put(f"/admin/events/{event}/overrides", json=overrides, headers=auth)
        assert response.status_code == 422, (overrides, response.text)
    assert client.get(f"/admin/events/{event}", headers=auth).json()["overrides"] == {}, "nothing was stored"


# --- hiding and duplicates ----------------------------------------------------

def test_hidden_and_duplicate_events_leave_the_feed(client, auth, admin, events):
    _, admin_auth = admin
    # A few minutes apart: the ranked feed already shows one card per title and start
    # time (ranking.distinct_rows); this checks the admin's own duplicate mark.
    original, copy, junk = events.make(1, 1.01, 2)

    assert client.patch(f"/admin/events/{junk}", json={"hidden": True}, headers=admin_auth).json()["hidden"] is True
    assert feed_card(client, auth, junk) is None
    client.patch(f"/admin/events/{junk}", json={"hidden": False}, headers=admin_auth)
    assert feed_card(client, auth, junk) is not None

    body = client.patch(f"/admin/events/{copy}", json={"duplicate_of": original}, headers=admin_auth).json()
    assert body["duplicate_of"] == original
    assert feed_card(client, auth, copy) is None and feed_card(client, auth, original) is not None
    client.patch(f"/admin/events/{copy}", json={"duplicate_of": None}, headers=admin_auth)
    assert feed_card(client, auth, copy) is not None


def test_hidden_events_leave_my_list_but_duplicates_stay(client, auth, admin, events):
    _, admin_auth = admin
    original, copy = events.make(1, 1)
    client.post(f"/events/{copy}/rsvp", headers=auth)
    client.patch(f"/admin/events/{copy}", json={"duplicate_of": original}, headers=admin_auth)
    assert [c["id"] for c in client.get("/me/rsvps", headers=auth).json()] == [copy]
    client.patch(f"/admin/events/{copy}", json={"hidden": True}, headers=admin_auth)
    assert client.get("/me/rsvps", headers=auth).json() == []


def test_duplicate_of_must_name_another_existing_event(client, admin, events):
    _, auth = admin
    (event,) = events.make(1)
    assert client.patch(f"/admin/events/{event}", json={"duplicate_of": event}, headers=auth).status_code == 422
    assert client.patch(f"/admin/events/{event}", json={"duplicate_of": 999999999}, headers=auth).status_code == 422
    assert client.patch("/admin/events/999999999", json={"hidden": True}, headers=auth).status_code == 404


# --- manual events ------------------------------------------------------------

def test_manual_event_is_created_under_the_manual_source(client, auth, admin, events):
    _, admin_auth = admin
    start = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(timespec="seconds")
    response = client.post("/admin/events", json={
        "title": "Typed in by hand",
        "start_time": start,
        "source_url": "https://harvard.campusgroups.com/events/123",
        "category": "social",
        "location_name": "Smith Center",
    }, headers=admin_auth)
    assert response.status_code == 201, response.text
    body = response.json()
    events.track(body["id"])
    assert body["source_id"] == "manual" and body["external_id"].startswith("manual-")
    assert body["confidence"] == 1.0 and body["category"] == "social"
    card = feed_card(client, auth, body["id"])
    assert card and card["title"] == "Typed in by hand" and card["location_name"] == "Smith Center"


def test_manual_event_is_validated_like_ingest(client, admin):
    _, auth = admin
    start = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(timespec="seconds")
    assert client.post("/admin/events", json={"title": "No url", "start_time": start}, headers=auth).status_code == 422
    assert client.post("/admin/events", json={
        "title": "Bad time", "start_time": "tomorrow", "source_url": "https://example.edu/e",
    }, headers=auth).status_code == 422


# --- sources and users --------------------------------------------------------

def test_source_stats_count_the_test_source(client, admin, events):
    _, auth = admin
    upcoming, past = events.make(1, -5)
    client.patch(f"/admin/events/{upcoming}", json={"hidden": True}, headers=auth)
    rows = {r["source_id"]: r for r in client.get("/admin/sources", headers=auth).json()}
    row = rows["test_source"]
    assert row["events"] >= 2 and row["upcoming"] >= 1 and row["hidden"] >= 1
    assert row["last_extracted_at"] is not None and 0 <= row["avg_confidence"] <= 1


def test_admins_change_roles_but_not_their_own(client, auth, admin, registered):
    admin_id, admin_auth = admin
    email, _, token = registered
    user_id = security.user_id_from_token(token)

    users = {u["id"]: u for u in client.get("/admin/users", headers=admin_auth).json()}
    assert users[user_id]["role"] == "user" and users[admin_id]["role"] == "admin"

    assert client.patch(f"/admin/users/{user_id}", json={"role": "admin"}, headers=admin_auth).json()["role"] == "admin"
    assert client.get("/admin/users", headers=auth).status_code == 200, "promoted users are admins at once"
    assert client.patch(f"/admin/users/{user_id}", json={"role": "user"}, headers=admin_auth).json()["role"] == "user"
    assert client.get("/admin/users", headers=auth).status_code == 403

    assert client.patch(f"/admin/users/{admin_id}", json={"role": "user"}, headers=admin_auth).status_code == 409
    assert client.patch("/admin/users/999999999", json={"role": "admin"}, headers=admin_auth).status_code == 404
    assert client.patch(f"/admin/users/{user_id}", json={"role": "owner"}, headers=admin_auth).status_code == 422
