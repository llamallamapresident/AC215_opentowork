"""Stated preferences at read time (decision 0008): the profile's picks shape a user's own
tastes every time they are read, never the stored totals and never the crowd's prior,
never fade, and give way as the user's own history grows.

Needs Postgres like the rest of the suite. Profiles are written with db.set_profile, as
PUT /me/profile does after validating them. The population test runs the offline pass,
which rewrites population_tastes, tag_similarity and user_neighbours.
"""
import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from recommender import pecking

from app import db, ranking

PREFIX = f"p{uuid.uuid4().hex[:6]}-"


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


@pytest.fixture(autouse=True)
def no_common_tags(monkeypatch):
    """Which tags ride on most upcoming events (ranking.common_tags, never a reason)
    depends on whatever else the test database holds at the moment; pinned to none here,
    so the reasons these tests read are the cards' own."""
    monkeypatch.setattr(ranking, "common_tags", lambda conn: frozenset())


@pytest.fixture
def events():
    """events(days_from_now, *keywords, category=None, source_id=...) inserts one event with
    those keywords (prefixed, this run's alone) and, if given, a taxonomy category; returns
    its id. `events.ids` lists them all. Removed afterwards."""
    ids = []

    def _make(days_from_now, *keywords, category=None, source_id="test_source"):
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, make_event(days_from_now, source_id))
            for word in keywords:
                conn.execute("INSERT INTO keywords (slug, label) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
                             (PREFIX + word, word))
                conn.execute("INSERT INTO event_keywords (event_id, keyword_slug, set_by) VALUES (%s, %s, 'llm')",
                             (event_id, PREFIX + word))
            if category:
                conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, %s, 'rule')"
                             " ON CONFLICT DO NOTHING", (event_id, category))
        ids.append(event_id)
        return event_id

    _make.ids = ids
    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM keywords WHERE slug LIKE %s", (PREFIX + "%",))


@pytest.fixture
def no_crowd(monkeypatch):
    """Exact numbers: the test database's crowd table (whatever other suites' offline
    passes left there) does not lean on this test's tastes."""
    monkeypatch.setattr(ranking, "population", lambda conn: {})


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def set_profile(uid, profile, now=None):
    now = now or datetime.now(timezone.utc)
    with db.connect() as conn:
        db.set_profile(conn, uid, profile, now)
        ranking.profile_changed(conn, uid, now)


def feed(client, auth, events, **params):
    mine = set(events.ids)
    body = client.get("/feed", headers=auth, params=params).json()
    return body, [c for c in body["events"] if c["id"] in mine]


def test_picks_shape_the_feed_at_read_time_and_are_never_stored(client, auth, events, no_crowd):
    arts = events(5, "gallery", category="arts")
    career = events(1, "resume", category="career")
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "less_categories": ["career"]})
    with db.connect() as conn:
        assert ranking.load_totals(conn, uid).tags == {}                 # nothing of the profile is stored
        assert ranking.check(conn, uid)["ok"]
        tastes = ranking.tastes_for(conn, uid)
    assert 0.6 < tastes("arts") < 0.8 and -0.65 < tastes("career") < -0.45   # a pick about as strong as a "less"
    _, cards = feed(client, auth, events)
    assert [c["id"] for c in cards] == [arts, career]   # the pick five days out over the less-of tomorrow
    picked = cards[0]["reasons"][0]
    assert cards[0]["reason"] == "profile"
    assert (picked["kind"], picked["label"], picked["detail"], picked["tags"]) == \
        ("profile", "You asked for arts & culture events", "From your profile", ["arts"])
    assert picked["weight"] > 0
    fewer = [r for r in cards[1]["reasons"] if r["kind"] == "profile"]
    assert [r["label"] for r in fewer] == ["You asked for fewer career events"] and fewer[0]["weight"] < 0


def test_a_stated_pick_never_fades(client, auth, no_crowd):
    uid = user_id(client, auth)
    long_ago = datetime.now(timezone.utc) - timedelta(days=120)
    set_profile(uid, {"tags": ["evening"], "sources": ["harvard_seas"]}, now=long_ago)
    with db.connect() as conn:
        today = ranking.tastes_for(conn, uid)
        in_a_season = ranking.tastes_for(conn, uid, datetime.now(timezone.utc) + timedelta(days=90))
    assert today("evening") > 0.5 and today("source:harvard_seas") > 0.5
    assert math.isclose(today("evening"), in_a_season("evening"))      # saved four months ago, read any day


def test_a_pick_speaks_until_the_users_own_history_says_more(client, auth, events, no_crowd):
    """Five hearts on arts events: the arts term now rests mostly on what the user did,
    and the card says so in those words, not "You picked"."""
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"]})
    fresh = events(9, "sculpture", category="arts")
    _, cards = feed(client, auth, events)
    assert cards[0]["reasons"][0]["kind"] == "profile"
    for d in (1, 2, 3, 4, 5):
        client.post(f"/events/{events(d, category='arts')}/interaction", json={"action": "like"}, headers=auth)
    card = next(c for c in feed(client, auth, events)[1] if c["id"] == fresh)
    arts = next(r for r in card["reasons"] if r["tags"] == ["arts"])
    assert arts["kind"] == "for-you" and arts["label"] == "You like arts & culture events"


def test_the_users_own_outcomes_outvote_a_pick(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"]})
    for d in (1, 2, 3, 4):
        client.post(f"/events/{events(d, category='arts')}/interaction", json={"action": "dislike"}, headers=auth)
    fresh = events(6, category="arts")
    with db.connect() as conn:
        assert ranking.tastes_for(conn, uid)("arts") < 0
    card = next(c for c in feed(client, auth, events)[1] if c["id"] == fresh)
    assert not any(r["kind"] == "profile" for r in card["reasons"])
    assert any(r["label"] == "You often pass on arts & culture events" and r["weight"] < 0 for r in card["reasons"])


def test_only_a_picked_tag_ever_reads_as_the_profiles(client, auth, events, no_crowd):
    """A pick moves its own tag's taste and nothing else: it sits at a fixed place on the
    centred scale (pecking.stated), outside the user's typical reaction, so a tag the user
    passed over and never picked reads exactly as it did, never "You asked for fewer".
    (Before round 1b a pick was an implicit +1 that also raised the user's typical
    engagement a little, and every card they had glanced at read a little colder.)"""
    uid = user_id(client, auth)
    passed = [events(d, "mixer") for d in (1, 2, 3, 4, 5)]
    client.post("/signals", headers=auth, json={"signals": [
        {"event_id": e, "kind": k, "surface": "deck"} for e in passed for k in ("impression", "pass")]})
    set_profile(uid, {"categories": ["arts"]})
    with db.connect() as conn:
        state = ranking.taste_state(conn, uid)
    mixer = PREFIX + "mixer"
    assert state.tastes(mixer) == state.revealed(mixer) < 0 and state.stated_share(mixer) == 0.0
    assert state.stated_share("arts") > 0.5
    fresh = events(6, "mixer")
    card = next(c for c in feed(client, auth, events)[1] if c["id"] == fresh)
    held = [r for r in card["reasons"] if r["tags"] == [mixer]]
    assert held and held[0]["kind"] == "held-back" and held[0]["weight"] < 0
    assert not any(r["kind"] == "profile" for r in card["reasons"])


def test_a_legacy_stored_profile_outcome_is_purged_when_the_profile_changes(client, auth, no_crowd):
    """Before 2026-11-18 the picks were stored in the totals as one implicit outcome. The
    next profile save rebuilds the user from their history, which no longer has it."""
    uid = user_id(client, auth)
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        legacy = pecking.rebuild_values([(1.0, now - timedelta(days=3), 1.0, ["arts", "film-screening"], "implicit")], now)
        ranking.save_totals(conn, uid, legacy, replace=True)
        db.set_profile(conn, uid, {"categories": ["arts"]}, now)
        assert not ranking.check(conn, uid)["ok"]            # what is stored is not history
        ranking.profile_changed(conn, uid, now)
        assert ranking.check(conn, uid)["ok"] and ranking.load_totals(conn, uid).tags == {}
        tastes = ranking.tastes_for(conn, uid)
    assert tastes("arts") > 0.5 and tastes("film-screening") == 0   # the pick still counts, read from the profile


def test_personalized_means_a_pick_or_some_evidence(client, auth, other_auth, events):
    events(1, "anything")
    uid = user_id(client, auth)
    body, cards = feed(client, auth, events)
    assert body["personalized"] is False and cards and all(c["match"] is None for c in cards)
    assert all(isinstance(c["score"], float) for c in cards)
    with db.connect() as conn:
        assert ranking.personalized(conn, uid) is False
    set_profile(uid, {"less_tags": ["ticketed"]})          # a "less" alone is something stated
    body, cards = feed(client, auth, events)
    assert body["personalized"] is True and all(c["match"] in ("top", "good", "fair", "low") for c in cards)
    soonest = client.get("/feed", headers=auth, params={"sort": "soonest", "limit": 5}).json()
    assert soonest["personalized"] is True
    assert all(c["score"] is None and c["match"] is None for c in soonest["events"])
    # No profile, one heart: a decision is enough. Looks alone are not: they order the
    # feed (the user's own order, not the crowd's), but earn no tiers.
    other = user_id(client, other_auth)
    looked = events(3, "anything")
    client.post("/signals", headers=other_auth, json={"signals": [
        {"event_id": looked, "kind": k, "ms": 30_000 if k == "dwell" else None, "surface": "catalog"}
        for k in ("impression", "dwell", "detail")]})
    body = client.get("/feed", headers=other_auth).json()
    assert body["personalized"] is False and all(c["match"] is None for c in body["events"])
    with db.connect() as conn:
        assert ranking.personalized(conn, other) is False and ranking.load_totals(conn, other).Wi > 0
    client.post(f"/events/{events(2, 'anything')}/interaction", json={"action": "like"}, headers=other_auth)
    with db.connect() as conn:
        assert ranking.personalized(conn, other) is True
    assert client.get("/feed", headers=other_auth).json()["personalized"] is True


@pytest.fixture
def stated_crowd():
    """Thirty accounts that stated the same picks and did nothing else; removed afterwards."""
    marker = f"test_stated_{uuid.uuid4().hex[:8]}"
    uids = []
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        for _ in range(30):
            name = f"st{uuid.uuid4().hex[:12]}"
            user = db.create_user(conn, f"{name}@example.com", name, "not-a-real-hash")
            db.set_profile(conn, user["id"], {"categories": ["arts"], "sources": [marker]}, now)
            uids.append(user["id"])
    yield marker, uids
    with db.connect() as conn:
        conn.execute("DELETE FROM users WHERE id = ANY(%s)", (uids,))


def test_thirty_students_who_pick_the_same_thing_are_not_a_crowd(stated_crowd):
    """The crowd's prior is what people did. Thirty profiles that tick the same source say
    nothing about what the campus saves, so the source is not in population_tastes; they
    do say these thirty people are alike, so they are each other's neighbours."""
    marker, uids = stated_crowd
    with db.connect() as conn:
        summary = ranking.offline(conn)
        pop = ranking.population(conn)
        links = conn.execute("SELECT user_id, neighbour_id, similarity FROM user_neighbours WHERE user_id = ANY(%s)",
                             (uids,)).fetchall()
        stored = conn.execute("SELECT count(*) AS n FROM user_stats WHERE user_id = ANY(%s)", (uids,)).fetchone()["n"]
    assert "source:" + marker not in pop and summary["neighbour_links"] >= 30 * 10
    assert stored == 0                                          # and nothing of them was stored
    by_user = {}
    for r in links:
        by_user.setdefault(r["user_id"], []).append(r)
    assert set(by_user) == set(uids)
    assert all(len(rows) == 10 and all(r["neighbour_id"] in uids and r["similarity"] > 0.99 for r in rows)
               for rows in by_user.values())
