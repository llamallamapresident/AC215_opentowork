"""The onboarding questionnaire's answers: GET/PUT /me/profile, `onboarded` on GET /me,
and the picks entering the ranking totals as evidence (app/ranking.py PROFILE_*).

Needs Postgres like the rest of the suite. Events carry taxonomy tags written straight
into event_tags, as the tagger would have. The ranked-order assertions look only at
this test's events, since the suite may run against a dev database with events of its own.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, ranking

PROFILE = {
    "categories": ["arts", "social"],
    "subcategories": ["film-screening", "games-trivia"],
    "tags": ["free", "food-provided"],
    "sources": ["harvard_gazette"],
    "about": "Junior in the College.",
    "interests": ["jazz", "trivia nights"],
}


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


# -- the routes -----------------------------------------------------------------------------

def test_a_new_account_has_no_profile_and_is_not_onboarded(client, auth):
    assert client.get("/me", headers=auth).json()["onboarded"] is False
    assert client.get("/me/profile", headers=auth).json() == {}


def test_put_replaces_the_profile_and_marks_the_account_onboarded(client, auth):
    response = client.put("/me/profile", json=PROFILE, headers=auth)
    assert response.status_code == 200, response.text
    assert response.json() == PROFILE
    assert client.get("/me/profile", headers=auth).json() == PROFILE
    assert client.get("/me", headers=auth).json()["onboarded"] is True
    # PUT replaces: {} (what Skip sends) clears it, and the account stays onboarded.
    assert client.put("/me/profile", json={}, headers=auth).json() == {}
    assert client.get("/me/profile", headers=auth).json() == {}
    assert client.get("/me", headers=auth).json()["onboarded"] is True


@pytest.mark.parametrize("body, where", [
    ({"nickname": "x"}, "nickname"),                             # not in the schema
    ({"tags": ["free-food"]}, "tags"),                           # the extractor's word, not the taxonomy's
    ({"categories": ["film-screening"]}, "categories"),          # a subcategory: wrong kind
    ({"subcategories": ["arts"]}, "subcategories"),              # a category: wrong kind
    ({"interests": [f"i{i}" for i in range(11)]}, "interests"),  # maxItems 10
    ({"about": "x" * 301}, "about"),                             # maxLength 300
    ({"sources": ["a", "a"]}, "sources"),                        # uniqueItems
    ({"categories": "arts"}, "categories"),                      # a string, not a list
])
def test_put_answers_422_and_stores_nothing(client, auth, body, where):
    response = client.put("/me/profile", json=body, headers=auth)
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert any(where in [str(part) for part in err["path"]] for err in detail), detail
    assert client.get("/me/profile", headers=auth).json() == {}
    assert client.get("/me", headers=auth).json()["onboarded"] is False


def test_a_body_that_is_not_an_object_is_422(client, auth):
    assert client.put("/me/profile", json=["arts"], headers=auth).status_code == 422


def test_unknown_sources_are_kept(client, auth):
    body = {"sources": ["harvard_hsph"]}
    assert client.put("/me/profile", json=body, headers=auth).json() == body


def test_the_profile_needs_a_token(client):
    assert client.get("/me/profile").status_code == 401
    assert client.put("/me/profile", json={}).status_code == 401


def test_profiles_are_per_account(client, auth):
    client.put("/me/profile", json={"categories": ["arts"]}, headers=auth)
    other = f"other-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": other, "username": other.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    other_auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/me/profile", headers=other_auth).json() == {}
    assert client.get("/me", headers=other_auth).json()["onboarded"] is False


# -- the picks as evidence in the ranking -------------------------------------------------

def make_event(days_from_now: float, source_id: str) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    return {
        "source_id": source_id,
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Test event",
        "start_time": start.isoformat(),
        "end_time": (start + timedelta(hours=1)).isoformat(),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }


@pytest.fixture
def events():
    """events(days_from_now, *tag_slugs, source_id=...) inserts one event carrying those
    taxonomy tags and returns its id; `events.ids` lists them all. Removed afterwards."""
    ids = []

    def _make(days_from_now, *slugs, source_id="test_source"):
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, make_event(days_from_now, source_id))
            for slug in slugs:
                conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, %s, 'rule')"
                             " ON CONFLICT DO NOTHING", (event_id, slug))
        ids.append(event_id)
        return event_id

    _make.ids = ids
    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))  # no cascade on this one
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))  # tags and rsvps cascade


def ranked_ids(client, auth, events):
    """This test's events, in the order the recommended feed serves them."""
    mine = set(events.ids)
    return [c["id"] for c in client.get("/feed", headers=auth).json()["events"] if c["id"] in mine]


def test_the_picks_enter_the_totals_and_the_feed(client, auth, events, monkeypatch):
    monkeypatch.setattr(ranking, "population", lambda conn: {})  # no crowd prior: the profile alone speaks
    film = events(3, "arts", "film-screening")
    fair = events(1, "career", "career-fair")  # sooner, so the clock alone would put it first
    uid = user_id(client, auth)
    with db.connect() as conn:
        assert ranking.tastes_for(conn, uid).known() == {}

    body = {"categories": ["arts"], "subcategories": ["film-screening"], "about": "Says nothing to the ranking."}
    assert client.put("/me/profile", json=body, headers=auth).status_code == 200
    with db.connect() as conn:
        tastes = ranking.tastes_for(conn, uid)
        assert tastes.known()["arts"] > 0
        assert tastes.known()["film-screening"] > 0
        assert "career" not in tastes.known()
        # The stored totals are exactly what a rebuild from the history gives: the
        # profile is part of the history, so --rebuild and --check keep it.
        assert ranking.check(conn, uid)["ok"]
    assert ranked_ids(client, auth, events) == [film, fair]

    # The old profile leaves with the new one: a cleared profile means no tastes at all.
    assert client.put("/me/profile", json={}, headers=auth).status_code == 200
    with db.connect() as conn:
        assert ranking.tastes_for(conn, uid).known() == {}
        assert ranking.check(conn, uid)["ok"]


def test_sources_are_picks_too(client, auth, events, monkeypatch):
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    gazette = events(3, source_id="harvard_gazette")
    other = events(1, source_id="test_source")
    assert client.put("/me/profile", json={"sources": ["harvard_gazette"]}, headers=auth).status_code == 200
    with db.connect() as conn:
        assert ranking.tastes_for(conn, user_id(client, auth)).known()["source:harvard_gazette"] > 0
    assert ranked_ids(client, auth, events) == [gazette, other]


def test_a_profile_of_words_alone_moves_nothing(client, auth):
    uid = user_id(client, auth)
    assert client.put("/me/profile", json={"about": "Only words.", "interests": ["jazz"]}, headers=auth).status_code == 200
    with db.connect() as conn:
        assert ranking.profile_bag(db.get_profile(conn, uid)) == []
        assert ranking.tastes_for(conn, uid).known() == {}


def test_profile_bag():
    assert ranking.profile_bag({}) == []
    assert ranking.profile_bag(PROFILE) == sorted([
        "arts", "social", "film-screening", "games-trivia", "free", "food-provided", "source:harvard_gazette",
    ])
