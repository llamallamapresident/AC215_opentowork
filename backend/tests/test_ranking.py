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
from recommender import pecking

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


@pytest.fixture(autouse=True)
def no_common_tags(monkeypatch):
    """Which tags ride on most upcoming events (ranking.common_tags, never a reason)
    depends on whatever else the test database holds at the moment; pinned to none here,
    so the reasons these tests read are the cards' own."""
    monkeypatch.setattr(ranking, "common_tags", lambda conn: frozenset())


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


def test_score_rows_scores_every_row_once_with_no_exploration(client, auth, events, monkeypatch):
    """The hook the assistant and the daily picks share with the feed: copies of the
    rows, best first, each with its score, the score without the clock and its reasons."""
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    a = events(1, "career-fair")
    c = events(3, "jazz")
    later = events(6, "jazz")
    client.post(f"/events/{events(5, 'jazz')}/rsvp", headers=auth)
    uid = user_id(client, auth)
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        rows = [r for r in db.feed_rows(conn, uid) if r["id"] in {a, c, later}]
        scored = ranking.score_rows(conn, uid, rows, now)
    assert [r["id"] for r in scored] == [c, later, a]
    assert all("score" not in r for r in rows)                    # copies: what was passed in is untouched
    for r in scored:
        assert r["score"] == round(r["score"], 9)
        assert math.isclose(r["score"] - r["match_score"], pecking.time_bonus(r["start_time"], now), abs_tol=1e-8)
        assert r["reasons"] and r["reason"] == r["reasons"][0]["kind"]
    assert ranking.score_rows(None, uid, []) == []                 # nothing to score: no query at all


def test_match_tiers_are_cut_from_the_users_own_cards():
    # Twenty undecided cards: the best three are top picks (10%, at least three), the best
    # seven top or good (35%: 7 exactly, where floats would say 7.000000000000001 and take
    # 8), and at most the worst five (25%) low, of those under the low floor.
    scores = [round(1.0 - i * 0.1, 2) for i in range(20)]       # 1.0 ... -0.9
    top, good, low = ranking.match_thresholds(scores)
    tiers = [ranking.match_tier(s, top, good, low) for s in scores]
    assert tiers == ["top"] * 3 + ["good"] * 4 + ["fair"] * 8 + ["low"] * 5
    # A lukewarm list: nothing clears the floors, so no top pick, a good match only where
    # the card scores above the good floor, and "low" only below the low floor.
    cuts = ranking.match_thresholds([0.1, 0.04, 0.0, -0.1])
    assert [ranking.match_tier(s, *cuts) for s in (0.1, 0.04, -0.1)] == ["good", "fair", "fair"]
    # Fewer cards than the minimum: the last stands in. None at all: the floors alone.
    assert ranking.match_thresholds([0.5, 0.3])[0] == (0.3, 0.0)
    top, good, low = ranking.match_thresholds([])
    assert [ranking.match_tier(s, top, good, low) for s in (0.25, 0.1, 0.0, -0.25)] == ["top", "good", "fair", "low"]


def test_ties_never_inflate_a_tier_and_low_stays_a_minority():
    """Cards with the same tags score exactly alike; placed by (match_score, score), the
    sooner of equal fits comes first, so a tier holds its share. And a heavy passer, with
    most of the catalogue below zero, sees "Less your thing" on a quarter of it at most."""
    n = 100
    ties = [(0.8, 0.8 + 0.2 * (n - i) / n) for i in range(40)]  # forty equal fits, sooner ones scoring a little more
    rest = [(0.1 - i * 0.01, 0.1 - i * 0.01) for i in range(60)]
    cuts = ranking.match_thresholds(ties + rest)
    tiers = [ranking.match_tier(k, *cuts) for k in ties + rest]
    assert tiers.count("top") == 10 and tiers[:10] == ["top"] * 10       # not all forty
    passer = [(-0.3 - i * 0.01, -0.3 - i * 0.01) for i in range(90)] + [(0.3, 0.3)] * 10
    cuts = ranking.match_thresholds(passer)
    tiers = [ranking.match_tier(k, *cuts) for k in passer]
    assert tiers.count("low") == 25 and all(t == "low" for t in tiers[65:90])   # the worst quarter only


TIER_ORDER = {"top": 0, "good": 1, "fair": 2, "low": 3}


def test_the_ranked_feed_carries_each_cards_score_and_tier(client, auth, events, monkeypatch):
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    jazz = [events(d, "jazz") for d in (2, 3, 4)]
    fairs = [events(d, "career-fair") for d in (2.5, 3.5, 4.5)]
    client.post(f"/events/{jazz[0]}/rsvp", headers=auth)
    client.post(f"/events/{fairs[0]}/interaction", json={"action": "dislike"}, headers=auth)
    body = client.get("/feed", headers=auth).json()
    assert body["personalized"] is True and body["next_cursor"] is None
    cards = {card["id"]: card for card in body["events"]}
    uid = user_id(client, auth)
    with db.connect() as conn:
        expected = {r["id"]: r["score"] for r in ranking.score_rows(conn, uid, db.feed_rows(conn, uid))}
    assert all(math.isclose(cards[i]["score"], expected[i], abs_tol=1e-6) for i in cards)
    # Every card has a tier, the saved one too, and a better match never has a worse tier.
    assert {cards[i]["match"] for i in cards} <= set(TIER_ORDER)
    assert cards[jazz[0]]["match"] is not None
    now = datetime.now(timezone.utc)
    by_match = sorted(cards.values(), key=lambda card: (   # placed as tiers place them: fit, then the whole score
        -round(card["score"] - pecking.time_bonus(datetime.fromisoformat(card["start_time"]), now), 6), -card["score"]))
    ranks = [TIER_ORDER[card["match"]] for card in by_match]
    assert ranks == sorted(ranks)
    assert TIER_ORDER[cards[jazz[1]]["match"]] < TIER_ORDER[cards[fairs[1]]["match"]]


def test_a_filtered_feed_tiers_its_cards_as_the_whole_feed_does(client, auth, events, monkeypatch):
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    picked = [events(d, "jazz") for d in (2, 3, 4)]
    with db.connect() as conn:
        for e in picked:
            conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, 'arts', 'rule')", (e,))
    client.post(f"/events/{events(5, 'jazz')}/rsvp", headers=auth)
    whole = {c["id"]: c for c in client.get("/feed", headers=auth).json()["events"]}
    only_arts = client.get("/feed", headers=auth, params={"category": "arts"}).json()["events"]
    assert {c["id"] for c in only_arts} >= set(picked)
    assert all(c["match"] == whole[c["id"]]["match"] for c in only_arts)


def test_command_line(client, auth, events, capsys):
    e = events(2, "jazz")
    client.post(f"/events/{e}/rsvp", headers=auth)
    uid = user_id(client, auth)
    assert ranking.main(["--rebuild", "--user", str(uid)]) == 0
    assert ranking.main(["--check", "--user", str(uid)]) == 0
    assert ranking.main(["--show", "--user", str(uid)]) == 0
    assert PREFIX + "jazz" in capsys.readouterr().out
