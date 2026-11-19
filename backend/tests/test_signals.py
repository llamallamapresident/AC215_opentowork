"""Implicit signals end to end: the log, the aggregates, the totals, the feed.

Needs Postgres like the rest of the suite. Events get keywords written straight into
event_keywords (and, where a test says so, taxonomy tags into event_tags), as the
classifier and the tagger would have. The offline test rewrites population_tastes,
so do not run the suite against a database whose population prior you want to keep
(it is recomputed by every nightly pass anyway).
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, ranking, signals

PREFIX = f"s{uuid.uuid4().hex[:6]}-"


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


@pytest.fixture(autouse=True)
def no_common_tags(monkeypatch):
    """Which tags ride on most upcoming events (ranking.common_tags, never a reason)
    depends on whatever else the test database holds at the moment; pinned to none here,
    so the reasons these tests read are the cards' own."""
    monkeypatch.setattr(ranking, "common_tags", lambda conn: frozenset())


@pytest.fixture
def events():
    """events(days_from_now, *keywords) inserts one event carrying those keywords and
    returns its id; `events.ids` lists them all. Everything is removed afterwards."""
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
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))  # no cascade on this one
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))  # signals, pairs, keywords cascade
        conn.execute("DELETE FROM keywords WHERE slug LIKE %s", (PREFIX + "%",))
        conn.execute("DELETE FROM population_tastes WHERE tag_slug LIKE %s", (PREFIX + "%",))


@pytest.fixture
def other_auth(client):
    email = f"other-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def post_signals(client, auth, *sigs):
    body = {"signals": [dict(s) for s in sigs]}
    response = client.post("/signals", json=body, headers=auth)
    assert response.status_code == 204, response.text
    return response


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
    mine = set(events.ids)
    return [c["id"] for c in feed_cards(client, auth, **params) if c["id"] in mine]


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def taste(uid, word):
    with db.connect() as conn:
        return ranking.tastes_for(conn, uid)(PREFIX + word)


def pair(uid, event_id):
    with db.connect() as conn:
        return conn.execute("SELECT * FROM pair_signals WHERE user_id = %s AND event_id = %s",
                            (uid, event_id)).fetchone()


def check_ok(uid):
    with db.connect() as conn:
        return ranking.check(conn, uid)["ok"]


def test_signals_need_a_token(client):
    assert client.post("/signals", json={"signals": [
        {"event_id": 1, "kind": "impression", "surface": "deck"}]}).status_code == 401


def test_engagement_lifts_an_event_and_the_totals_check_out(client, auth, events):
    a = events(1, "career-fair")
    a2 = events(1.5, "career-fair")
    b = events(2, "lecture")
    c = events(3, "jazz")
    post_signals(client, auth,
                 {"event_id": c, "kind": "impression", "surface": "deck", "position": 2},
                 {"event_id": c, "kind": "dwell", "ms": 25_000, "surface": "deck", "position": 2},
                 {"event_id": c, "kind": "detail", "surface": "deck"},
                 {"event_id": c, "kind": "link", "surface": "deck"},
                 {"event_id": a, "kind": "impression", "surface": "deck", "position": 0},
                 {"event_id": a, "kind": "pass", "surface": "deck"},
                 {"event_id": a2, "kind": "impression", "surface": "deck", "position": 1},
                 {"event_id": a2, "kind": "pass", "surface": "deck"})
    uid = user_id(client, auth)
    assert taste(uid, "jazz") > 0 > taste(uid, "career-fair")
    assert taste(uid, "lecture") == 0
    # The engaged jazz event outranks the sooner neutral lecture; the fairs the user
    # passed over twice sink below it. (One quick pass by a brand-new user is a mild no,
    # under the noise cut on its own: a glance is not a verdict. Decision 0007.)
    assert feed_ids(client, auth, events) == [c, b, a, a2]
    row = pair(uid, c)
    assert row["impressions"] == 1 and row["dwell_ms"] == 25_000 and row["links"] == 1
    assert row["rank_n"] == 2 and row["rank_sum"] == 4 and row["applied_at"] is not None
    assert check_ok(uid)


def test_a_dwell_report_is_never_believed_past_the_cap(client, auth, events):
    e = events(1, "jazz")
    post_signals(client, auth, {"event_id": e, "kind": "dwell", "ms": 7_200_000, "surface": "deck"})
    uid = user_id(client, auth)
    with db.connect() as conn:
        row = conn.execute("SELECT ms FROM event_signals WHERE user_id = %s AND event_id = %s", (uid, e)).fetchone()
    assert row["ms"] == 120_000
    assert pair(uid, e)["dwell_ms"] == 120_000


def test_unknown_events_are_skipped_not_an_error(client, auth, events):
    e = events(1, "jazz")
    post_signals(client, auth,
                 {"event_id": 999_999_999, "kind": "impression", "surface": "deck"},
                 {"event_id": e, "kind": "impression", "surface": "deck"})
    uid = user_id(client, auth)
    with db.connect() as conn:
        n = conn.execute("SELECT count(*) AS n FROM event_signals WHERE user_id = %s", (uid,)).fetchone()["n"]
    assert n == 1


def test_explicit_outcomes_own_the_pair(client, auth, events):
    e = events(2, "jazz")
    uid = user_id(client, auth)
    post_signals(client, auth,
                 {"event_id": e, "kind": "impression", "surface": "deck"},
                 {"event_id": e, "kind": "dwell", "ms": 30_000, "surface": "deck"},
                 {"event_id": e, "kind": "link", "surface": "deck"})
    assert taste(uid, "jazz") > 0 and pair(uid, e)["applied_at"] is not None

    # A dislike supersedes the engagement: the implicit contribution leaves entirely.
    client.post(f"/events/{e}/interaction", json={"action": "dislike"}, headers=auth)
    assert taste(uid, "jazz") < 0 and pair(uid, e)["applied_at"] is None
    assert check_ok(uid)

    # Taking the dislike back (skip) lets the engagement evidence speak again.
    client.post(f"/events/{e}/interaction", json={"action": "skip"}, headers=auth)
    assert taste(uid, "jazz") > 0 and pair(uid, e)["applied_at"] is not None
    assert check_ok(uid)

    # Signals that arrive while an explicit outcome owns the pair stay out of the totals.
    client.post(f"/events/{e}/rsvp", headers=auth)
    post_signals(client, auth, {"event_id": e, "kind": "dwell", "ms": 10_000, "surface": "panel"})
    assert pair(uid, e)["applied_at"] is None and pair(uid, e)["dwell_ms"] == 40_000
    assert check_ok(uid)


def test_taxonomy_slugs_are_in_the_bag(client, auth, events):
    e = events(2)  # no keywords at all
    with db.connect() as conn:
        conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, 'food-provided', 'rule')"
                     " ON CONFLICT DO NOTHING", (e,))
        assert "food-provided" in ranking.event_bag(conn, e)
    client.post(f"/events/{e}/rsvp", headers=auth)
    uid = user_id(client, auth)
    with db.connect() as conn:
        assert ranking.tastes_for(conn, uid)("food-provided") > 0
    assert check_ok(uid)


def test_a_new_users_feed_spreads_the_categories(client, auth, events, monkeypatch):
    """The exploration pass: three soonest arts events must not open the feed three
    in a row for a user with no history; the best academic and career events are
    pulled up between them. Runs ranked() on this test's rows alone (the dev
    database's own events and population prior would drown an exact assertion)
    and fades out with evidence (the recommender package tests cover the fade)."""
    facets = ["arts", "arts", "arts", "academic", "career"]
    with db.connect() as conn:
        for day, facet in enumerate(facets, start=1):
            e = events(day, "spread")
            conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, %s, 'rule')"
                         " ON CONFLICT DO NOTHING", (e, facet))
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    uid = user_id(client, auth)
    mine = set(events.ids)
    with db.connect() as conn:
        rows = [r for r in db.feed_rows(conn, uid) if r["id"] in mine]
        ranked_rows = ranking.ranked(conn, uid, rows)
    ordered = [r["id"] for r in ranked_rows]
    assert ordered == [events.ids[0], events.ids[3], events.ids[4], events.ids[1], events.ids[2]]
    # Provenance: the pulled-up academic and career events say explore, the rest nothing.
    reasons = {r["id"]: r["reason"] for r in ranked_rows}
    assert reasons[events.ids[3]] == "explore" and reasons[events.ids[4]] == "explore"
    assert reasons[events.ids[0]] == "soon"  # tomorrow: the clock is all a no-history feed has to say
    assert feed_ids(client, auth, events, sort="soonest") == events.ids  # the baseline untouched


def test_cards_say_why_they_were_recommended(client, auth, other_auth, events, monkeypatch):
    a = events(1, "career-fair")
    c = events(3, "jazz")
    saved = events(5, "jazz")
    client.post(f"/events/{saved}/rsvp", headers=auth)

    def card_of(headers, event_id):
        cards = client.get("/feed", headers=headers).json()["events"]
        return next(card for card in cards if card["id"] == event_id)

    def reason_of(headers, event_id):
        return card_of(headers, event_id)["reason"]

    # The user's own going scored the other jazz event up, and the card says which
    # save did it: the tag, and the event the user saved that carries it.
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    assert reason_of(auth, c) == "for-you"
    # The jazz event's reasons are its score's terms: the user's taste for the keyword and
    # for the source, each its own line with its weight. Never the saved event's title.
    rows = card_of(auth, c)["reasons"]
    by_text = {r["summary"]: r for r in rows}
    assert by_text["You like events about jazz"]["tags"] == [PREFIX + "jazz"]
    assert by_text["You like Test Source events"]["tags"] == ["source:test_source"]
    weights = [r["weight"] for r in rows]
    assert all(w > 0 for w in weights) and weights == sorted(weights, reverse=True)
    assert not any("Test event" in r["summary"] + (r["detail"] or "") for r in rows)
    # The career fair shares only the source with the save, and starts tomorrow: two
    # terms, both listed, in the order of their weight.
    a_kinds = [r["kind"] for r in card_of(auth, a)["reasons"]]
    assert set(a_kinds) == {"for-you", "soon"}
    assert any(r["summary"] == "You like Test Source events" for r in card_of(auth, a)["reasons"])
    # A fresh user with a crowd prior sees the crowd's reason instead.
    monkeypatch.setattr(ranking, "population", lambda conn: {PREFIX + "jazz": 0.5})
    assert reason_of(other_auth, c) == "popular"
    # The plain clock order carries no marks.
    soonest = feed_cards(client, auth, sort="soonest")
    assert all(card["reason"] is None and card["reasons"] == [] for card in soonest if card["id"] in set(events.ids))


def test_the_crowd_and_discount_tables_are_read_once_until_they_change(events):
    """Both only change at the nightly pass, so a process keeps them; a change to either
    table, a pass or a hand edit, is seen on the next read."""
    with db.connect() as conn:
        ranking.clear_caches()
        pop, sim = ranking.population(conn), ranking.similarity(conn)
        assert ranking.population(conn) is pop and ranking.similarity(conn) is sim
        conn.execute("INSERT INTO population_tastes (tag_slug, taste, as_of) VALUES (%s, 0.3, now())",
                     (PREFIX + "cached",))
        assert ranking.population(conn) is not pop and ranking.population(conn)[PREFIX + "cached"] == 0.3
        conn.execute("DELETE FROM population_tastes WHERE tag_slug = %s", (PREFIX + "cached",))
        assert PREFIX + "cached" not in ranking.population(conn)
        assert ranking.similarity(conn) is sim


def test_offline_pass_builds_the_population_prior_for_new_users(client, auth, other_auth, events):
    a = events(1, "career-fair")
    c = events(3, "jazz")
    jazz_nights = [events(d, "jazz") for d in (5, 6, 7)]
    # One enthusiast is not a crowd: population_tastes shrinks by k_pop imaginary
    # indifferent users, so it takes a few accounts before new users feel the prior.
    crowd = [auth]
    for i in range(2):
        email = f"crowd-{uuid.uuid4().hex[:12]}@example.com"
        token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
        crowd.append({"Authorization": f"Bearer {token}"})
    for headers in crowd:
        for e in jazz_nights:
            client.post(f"/events/{e}/rsvp", headers=headers)
    with db.connect() as conn:
        summary = ranking.offline(conn)
        assert summary["population_tags"] > 0
        pop = ranking.population(conn)
    assert pop.get(PREFIX + "jazz", 0) > 0.1  # past the noise cut, so it actually ranks
    # A brand-new user has no history; the population prior still ranks jazz first.
    assert feed_ids(client, other_auth, events)[0] == c
    assert feed_ids(client, other_auth, events, sort="soonest")[0] == a
