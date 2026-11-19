"""GET /me/taste and the written profile behind it (app/persona.py): what Yardbird knows
about a user, in words and in numbers, from their picks and their history alone.

Needs Postgres like the rest of the suite. The crowd's table is patched out where the
numbers must be exact; profiles are written with db.set_profile, as PUT /me/profile does.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, persona, ranking

PREFIX = f"q{uuid.uuid4().hex[:6]}-"


@pytest.fixture
def events():
    """events(days_from_now, *keywords, title=...) inserts one event carrying those keywords
    (prefixed) and returns its id. Removed afterwards."""
    ids = []

    def _make(days_from_now, *keywords, title="Test event"):
        start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
        event = {"source_id": "test_source", "external_id": f"test-{uuid.uuid4().hex[:12]}",
                 "source_url": "https://example.edu/events/test", "title": title,
                 "start_time": start.isoformat(), "end_time": (start + timedelta(hours=1)).isoformat(),
                 "extracted_at": datetime.now(timezone.utc).isoformat()}
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, event)
            for word in keywords:
                conn.execute("INSERT INTO keywords (slug, label) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
                             (PREFIX + word, word))
                conn.execute("INSERT INTO event_keywords (event_id, keyword_slug, set_by) VALUES (%s, %s, 'llm')",
                             (event_id, PREFIX + word))
        ids.append(event_id)
        return event_id

    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM keywords WHERE slug LIKE %s", (PREFIX + "%",))


@pytest.fixture
def no_crowd(monkeypatch):
    monkeypatch.setattr(ranking, "population", lambda conn: {})


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def set_profile(uid, profile):
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        db.set_profile(conn, uid, profile, now)
        ranking.profile_changed(conn, uid, now)


def test_taste_needs_a_token(client):
    assert client.get("/me/taste").status_code == 401


def test_a_newcomer_is_told_so(client, auth):
    body = client.get("/me/taste", headers=auth).json()
    assert body["summary"] == persona.NEW_USER_TEXT
    assert body["personalized"] is False and body["likes"] == [] and body["passes"] == []
    assert body["stated"] == {} and body["activity"] == {"decisions": 0, "saved": 0}
    assert datetime.fromisoformat(body["as_of"]).tzinfo is not None
    assert len(body["crowd"]) <= persona.TASTE_CROWD and all(t["origin"] == "crowd" for t in body["crowd"])


def test_picks_and_history_in_words_and_numbers(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "subcategories": ["film-screening", "lecture"],
                      "tags": ["grad-students", "evening"], "sources": ["harvard_seas"],
                      "less_categories": ["career"], "less_tags": ["ticketed"]})
    for d in (1, 2, 3):
        client.post(f"/events/{events(d, 'jazz', title='Secret jazz night')}/interaction",
                    json={"action": "like"}, headers=auth)
    client.post(f"/events/{events(4, 'jazz', title='Another secret night')}/rsvp", headers=auth)
    body = client.get("/me/taste", headers=auth).json()

    assert body["personalized"] is True
    assert body["activity"] == {"decisions": 4, "saved": 1}
    assert body["stated"]["less_categories"] == ["career"] and "about" not in body["stated"]
    likes = {t["tag"]: t for t in body["likes"]}
    assert (likes["arts"]["kind"], likes["arts"]["label"], likes["arts"]["origin"]) == ("category", "Arts & Culture", "stated")
    assert (likes["film-screening"]["kind"], likes["film-screening"]["label"]) == ("subcategory", "Film")
    assert (likes["evening"]["kind"], likes["source:harvard_seas"]["label"]) == ("tag", "Harvard SEAS")
    jazz = likes[PREFIX + "jazz"]
    assert (jazz["kind"], jazz["label"], jazz["origin"]) == ("keyword", "jazz", "revealed") and jazz["taste"] > 0
    passes = {t["tag"]: t for t in body["passes"]}
    assert passes["career"]["origin"] == "stated" and passes["career"]["taste"] < 0 and "ticketed" in passes
    terms = body["likes"] + body["passes"]
    assert [t["taste"] for t in body["likes"]] == sorted((t["taste"] for t in body["likes"]), reverse=True)
    assert {t["strength"] for t in terms} <= {1, 2, 3} and max(t["strength"] for t in terms) == 3

    lines = body["summary"].split("\n")
    assert lines == [
        "Who: a grad student.",
        "Interested in: Arts & Culture, especially Film; Lecture (Academic).",
        "Prefers: evening events.",
        "Organizers they like: Harvard SEAS.",
        "Wants less of: career events, ticketed events.",
        "From their activity, leans toward: events about jazz, Test Source events.",
        "Activity: hearted, saved or turned down 4 events in the last 6 weeks; 1 upcoming event saved.",
    ]
    assert "Secret" not in body["summary"] and "secret" not in body["summary"]   # never the titles of saves


def test_who_names_the_person_and_an_event_audience_is_a_preference(client, auth, no_crowd):
    """'Who:' is who the user is, the questionnaire's "I'm a…" tags; families-kids says
    who an event suits, so it reads as a preference, not as the person."""
    uid = user_id(client, auth)
    set_profile(uid, {"tags": ["families-kids", "undergrads", "evening"]})
    lines = client.get("/me/taste", headers=auth).json()["summary"].split("\n")
    assert lines == ["Who: an undergrad.", "Prefers: family-friendly events, evening events."]

    set_profile(uid, {"tags": ["grad-students", "alumni", "virtual", "in-person"],
                      "less_tags": ["registration-required"], "less_sources": ["harvard_ilab"]})
    assert client.get("/me/taste", headers=auth).json()["summary"].split("\n") == [
        "Who: a grad student and an alum.",
        "Prefers: online events, in-person events.",
        "Wants less of: events that need registration, Harvard Innovation Labs events.",
    ]

    set_profile(uid, {"tags": ["families-kids"]})
    assert client.get("/me/taste", headers=auth).json()["summary"] == "Prefers: family-friendly events."


def test_the_retrieval_query_holds_only_what_the_user_wants(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "sources": ["harvard_bkc"], "less_categories": ["career"]})
    for d in (1, 2, 3):
        client.post(f"/events/{events(d, 'robotics')}/rsvp", headers=auth)
    with db.connect() as conn:
        described = persona.describe(conn, uid)
        again = persona.describe(conn, uid)
    assert described.query.startswith("Arts & Culture, Berkman Klein Center")
    assert "robotics" in described.query and "Career" not in described.query
    assert (described.text, described.hash) == (again.text, again.hash)          # deterministic


def test_the_learned_lines_need_history_not_a_glance(client, auth, events, no_crowd):
    """One long look is a first guess, not "leans toward"; three passes on the same kind
    of event are "usually passes on", while cards merely seen, however many, are not
    passing on them."""
    uid = user_id(client, auth)
    glanced = events(1, "poetry")
    passed = [events(d, "mixer") for d in (2, 3, 4)]
    seen = [events(d, "lecture") for d in (5, 6, 7, 8, 9, 10)]
    client.post("/signals", headers=auth, json={"signals": [
        {"event_id": glanced, "kind": "impression", "surface": "deck"},
        {"event_id": glanced, "kind": "dwell", "ms": 30_000, "surface": "deck"},
        *[{"event_id": e, "kind": k, "surface": "deck"} for e in passed for k in ("impression", "pass")],
        *[{"event_id": e, "kind": "impression", "surface": "catalog"} for e in seen],
    ]})
    text = client.get("/me/taste", headers=auth).json()["summary"]
    assert "poetry" not in text and "lecture" not in text
    assert "Usually passes on: events about mixer" in text


def test_a_learned_taste_against_a_pick_says_so(client, auth, events, no_crowd):
    """Hearts on what they asked for less of: the profile shows the tension rather than
    two lines that disagree without a word."""
    uid = user_id(client, auth)
    set_profile(uid, {"less_categories": ["arts"]})
    for d in (1, 2, 3):
        e = events(d, "sculpture")
        with db.connect() as conn:
            conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, 'arts', 'rule')", (e,))
        client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth)
    text = client.get("/me/taste", headers=auth).json()["summary"]
    assert "Wants less of: arts & culture events." in text
    assert "arts & culture events (though they asked for fewer)" in text


def test_friends_with_plans_are_counted_never_named(client, auth, other_auth, events, no_crowd):
    uid, friend = user_id(client, auth), user_id(client, other_auth)
    lo, hi = sorted((uid, friend))
    with db.connect() as conn:
        conn.execute("INSERT INTO friendships (user_lo, user_hi, requested_by, status) VALUES (%s, %s, %s, 'accepted')",
                     (lo, hi, lo))
    client.post(f"/events/{events(3, 'jazz')}/rsvp", headers=other_auth)
    text = client.get("/me/taste", headers=auth).json()["summary"]
    assert "Friends: 1 friend has upcoming plans." in text
    friend_name = client.get("/me", headers=other_auth).json()["username"]
    assert friend_name not in text


def test_everything_fits_its_limits(client, auth):
    """A profile at every list's maximum still writes a summary within 900 characters and
    a query within 300, and the lists keep their sizes."""
    with db.connect() as conn:
        index = db.tag_index(conn)
    by_kind = {k: [s for s, r in index.items() if r["kind"] == k] for k in ("category", "subcategory", "general")}
    half = lambda xs: xs[: len(xs) // 2]  # noqa: E731  more and less never share a value
    rest = lambda xs: xs[len(xs) // 2:]  # noqa: E731
    sources = ["harvard_seas", "harvard_hbs", "harvard_library", "harvard_ocs", "harvard_hks", "harvard_ilab",
               "harvard_art_museums", "harvard_radcliffe", "harvard_bkc", "harvard_hdsi"]
    profile = {"categories": half(by_kind["category"]), "subcategories": half(by_kind["subcategory"])[:20],
               "tags": half(by_kind["general"])[:20], "sources": sources[:5],
               "less_categories": rest(by_kind["category"]), "less_subcategories": rest(by_kind["subcategory"])[:20],
               "less_tags": rest(by_kind["general"])[:20], "less_sources": sources[5:]}
    uid = user_id(client, auth)
    set_profile(uid, profile)
    body = client.get("/me/taste", headers=auth).json()
    assert len(body["summary"]) <= persona.TEXT_LIMIT
    assert len(body["likes"]) <= persona.TASTE_LIKES and len(body["passes"]) <= persona.TASTE_PASSES
    with db.connect() as conn:
        described = persona.describe(conn, uid)
    assert 0 < len(described.query) <= persona.QUERY_LIMIT
