"""Decision 0007 in the backend: a lurker's looks earn a personal feed, the nightly
pass learns who shares whose tastes and which tags ride together, the feed says why
each card is where it is, and the engagement fit stops reading a pair at its decision.

Needs Postgres like the rest of the suite. The offline test rewrites population_tastes,
tag_similarity and user_neighbours, as the nightly pass does.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from recommender import engagement, pecking

from app import db, ranking

PREFIX = f"w{uuid.uuid4().hex[:6]}-"


def make_event(days_from_now: float, title: str = "Test event", source_id: str = "test_source") -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    return {
        "source_id": source_id,
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": title,
        "start_time": start.isoformat(),
        "end_time": (start + timedelta(hours=1)).isoformat(),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }


@pytest.fixture
def events():
    """events(days_from_now, *keywords, category=None, title=...) inserts one event with
    those keywords (prefixed, so they are this run's alone) and, if given, a taxonomy
    category; returns its id. `events.ids` lists them all. Removed afterwards."""
    ids = []

    def _make(days_from_now, *keywords, category=None, title="Test event", source_id="test_source"):
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, make_event(days_from_now, title, source_id))
            for word in keywords:
                slug = PREFIX + word
                conn.execute("INSERT INTO keywords (slug, label) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
                             (slug, word))
                conn.execute("INSERT INTO event_keywords (event_id, keyword_slug, set_by) VALUES (%s, %s, 'llm')",
                             (event_id, slug))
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
        conn.execute("DELETE FROM population_tastes WHERE tag_slug LIKE %s", (PREFIX + "%",))
        conn.execute("DELETE FROM tag_similarity WHERE tag_a LIKE %s OR tag_b LIKE %s", (PREFIX + "%", PREFIX + "%"))


def register(client):
    email = f"stream-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def post_signals(client, auth, *sigs):
    response = client.post("/signals", json={"signals": [dict(s) for s in sigs]}, headers=auth)
    assert response.status_code == 204, response.text


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def cards(client, auth, events):
    mine = set(events.ids)
    return [c for c in client.get("/feed", headers=auth).json()["events"] if c["id"] in mine]


def test_a_lurker_earns_a_personal_feed(client, auth, events, monkeypatch):
    """Looks and not one press: the feed is still this user's own order, not the
    crowd's category shares. Before 0007 exploration counted explicit outcomes only,
    so a user who never clicked stayed on the crowd's shares forever."""
    arts = [events(d, "gallery", category="arts") for d in (1, 2, 3)]
    wellness = [events(d, "yoga", category="wellness") for d in (4, 5, 6)]
    career = [events(d, "resume", category="career") for d in (7, 8, 9)]
    for _ in range(3):  # a few sessions: every card seen, only the wellness ones read and opened
        post_signals(
            client, auth,
            *[{"event_id": e, "kind": "impression", "surface": "deck", "position": i}
              for i, e in enumerate(arts + wellness + career)],
            *[{"event_id": e, "kind": "dwell", "ms": 40_000, "surface": "deck", "position": 4} for e in wellness],
            *[{"event_id": e, "kind": "detail", "surface": "deck", "position": 4} for e in wellness],
        )
    uid = user_id(client, auth)
    with db.connect() as conn:
        totals = ranking.load_totals(conn, uid)
    assert totals.W == 0 and totals.Wi > 0                 # nothing explicit, plenty implicit
    assert pecking.explore_strength(totals) < 1.0          # so the personal path, not the spread
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    feed = cards(client, auth, events)
    assert feed[0]["id"] in wellness                       # what they lingered on leads
    assert any(r["kind"] == "for-you" and "wellness" in r["tags"] for r in feed[0]["reasons"])


def test_people_with_similar_tastes_lift_an_event_and_the_card_says_so(client, auth, events):
    """Three people who saved the same jazz nights as this user also saved one more
    event: the nightly pass makes them neighbours, the feed lifts that event for the
    user and the card names the stream. The pass also learns that two tags which
    rode the same events are alike."""
    nights = [events(d, "jazz", "live-music", title=f"Jazz night {d}") for d in (2, 3, 4)]
    target = events(8, "jazz", title="The one the neighbours found")
    other = events(9, "jazz", title="The one nobody saved")
    crowd = [register(client) for _ in range(3)]
    for headers in [auth] + crowd:
        for e in nights:
            client.post(f"/events/{e}/rsvp", headers=headers)
    for headers in crowd:
        client.post(f"/events/{target}/rsvp", headers=headers)
    with db.connect() as conn:
        summary = ranking.offline(conn)
        assert summary["neighbour_links"] > 0 and summary["similar_pairs"] > 0
        uid = user_id(client, auth)
        mine = {r["neighbour_id"] for r in conn.execute(
            "SELECT neighbour_id FROM user_neighbours WHERE user_id = %s", (uid,))}
        assert {user_id(client, h) for h in crowd} <= mine
        sim = ranking.similarity(conn)
        assert sim[PREFIX + "jazz"][PREFIX + "live-music"] >= 0.2   # they rode the same events
    feed = cards(client, auth, events)
    order = [c["id"] for c in feed]
    assert order.index(target) < order.index(other)         # same tags, same clock: the neighbours decide
    card = next(c for c in feed if c["id"] == target)
    like_you = next(r for r in card["reasons"] if r["kind"] == "people-like-you")
    assert like_you["count"] == 3 and like_you["summary"] == "Saved by 3 people with tastes like yours"
    assert like_you["weight"] > 0                       # the neighbours' term of the score
    assert any(r["kind"] == "for-you" and r["tags"] == [PREFIX + "jazz"] for r in card["reasons"])
    assert not any("Jazz night" in r["summary"] for r in card["reasons"])


def test_the_fit_reads_a_pair_only_up_to_its_decision(client, auth, events):
    """What the user did before saving predicts the save; what they did after is its
    echo. The fit's rows stop at the decision (plus a short grace)."""
    e = events(2, "jazz")
    uid = user_id(client, auth)
    post_signals(client, auth,
                 {"event_id": e, "kind": "impression", "surface": "deck", "position": 0},
                 {"event_id": e, "kind": "dwell", "ms": 5_000, "surface": "deck", "position": 0})
    client.post(f"/events/{e}/rsvp", headers=auth)
    with db.connect() as conn:
        # The re-reads that follow a save, an hour later by the signal log's clock.
        conn.execute(
            "INSERT INTO event_signals (user_id, event_id, kind, ms, surface, position, created_at) VALUES"
            " (%(u)s, %(e)s, 'dwell', 90000, 'deck', 0, now() + interval '1 hour'),"
            " (%(u)s, %(e)s, 'detail', NULL, 'deck', 0, now() + interval '1 hour')", {"u": uid, "e": e})
        rows = conn.execute(ranking.FIT_SQL, {"cap": engagement.DWELL_PAIR_CAP_MS, "grace": ranking.FIT_GRACE}).fetchall()
        live = conn.execute("SELECT dwell_ms, details FROM pair_signals WHERE user_id = %s AND event_id = %s",
                            (uid, e)).fetchone()
    row = next(r for r in rows if r["user_id"] == uid and r["event_id"] == e)
    assert (row["impressions"], row["dwell_ms"], row["details"]) == (1, 5_000, 0)
    assert row["rsvp_status"] == "going"                   # the label still comes from the outcome
    assert live is None or live["dwell_ms"] == 5_000       # the aggregates the feed reads were never touched


def test_a_user_who_keeps_choosing_one_source_is_told_so(client, auth, events, monkeypatch):
    """The source is in the bag: hearts on one organizer's events and Not for me on
    another's, all on the same topic, teach a taste for the organizer itself. Its
    unseen events then lead, and the card says why in those terms, not by listing
    the events the user saved."""
    loved = [events(d, "policy", source_id="test_loved_school") for d in (2, 3)]
    passed = [events(d, "policy", source_id="test_other_school") for d in (2.5, 3.5)]
    fresh_loved = events(9, "policy", source_id="test_loved_school")
    fresh_other = events(8, "policy", source_id="test_other_school")   # sooner, same topic
    for e in loved:
        client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth)
    for e in passed:
        client.post(f"/events/{e}/interaction", json={"action": "dislike"}, headers=auth)
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    order = [c["id"] for c in cards(client, auth, events)]
    assert order.index(fresh_loved) < order.index(fresh_other)
    card = next(c for c in cards(client, auth, events) if c["id"] == fresh_loved)
    top = card["reasons"][0]
    assert top["kind"] == "for-you" and top["tags"] == ["source:test_loved_school"]
    assert top["summary"] == "You like Test Loved School events" and top["weight"] > 0
    # And the other school's card says what holds it back, with a negative weight.
    other = next(c for c in cards(client, auth, events) if c["id"] == fresh_other)
    held = [r for r in other["reasons"] if r["kind"] == "held-back"]
    assert held and held[0]["summary"] == "You often pass on Test Other School events" and held[0]["weight"] < 0


def test_exploration_is_spaced_over_the_cards_the_deck_shows(client, auth, events, monkeypatch):
    """Hearted cards are hidden by the deck, so the variety pass must not space its
    picks among them: with many hearts on one school's academic events, the first
    undecided card is still that school's, and at most one of the first three is
    something else."""
    hearted = [events(1 + d / 10, "policy", category="academic", source_id="test_loved_school")
               for d in range(10)]
    fresh = [events(3 + d, "policy", category="academic", source_id="test_loved_school") for d in range(4)]
    others = [events(2 + d, "gallery", category="arts", source_id="test_other_school") for d in range(4)]
    for e in hearted:
        client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth)
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    shown = [c["id"] for c in cards(client, auth, events) if not c["liked"]]
    assert shown[0] in fresh
    assert sum(1 for e in shown[:3] if e in others) <= 1
    assert set(shown) == set(fresh) | set(others)


def test_a_few_hearts_on_one_source_still_leave_room_for_others(client, auth, events, monkeypatch):
    """Three hearts on one school and nothing against the others: the school leads, but
    its run is broken up early by cards resting on something else. A school the user
    keeps turning down is not pulled in for variety: it is the scores that decide."""
    for d in (1, 1.2, 1.4):
        client.post(f"/events/{events(d, 'policy', source_id='test_loved_school')}/interaction",
                    json={"action": "like"}, headers=auth)
    loved = [events(3 + d / 10, "policy", source_id="test_loved_school") for d in range(6)]
    neutral = [events(4 + d / 10, "gallery", source_id="test_neutral_school") for d in range(3)]
    monkeypatch.setattr(ranking, "population", lambda conn: {})
    uid = user_id(client, auth)

    def deck():
        # This test's events alone: the dev database's own events would be the ones
        # pulled in otherwise, and the assertion could not see them.
        mine = set(events.ids)
        with db.connect() as conn:
            rows = [r for r in db.feed_rows(conn, uid) if r["id"] in mine]
            return [r["source_id"] for r in ranking.ranked(conn, uid, rows) if not r["liked"]]

    sources = deck()
    # The loved school leads, but the run is broken up early: the longer it goes on, the
    # more a card resting on something else is worth (pecking.vary).
    assert sources[0] == "test_loved_school"
    assert "test_neutral_school" in sources[:4], sources
    longest = run = 1
    for a, b in zip(sources, sources[1:]):
        run = run + 1 if a == b else 1
        longest = max(longest, run if a == "test_loved_school" else 0)
    assert longest <= 3, sources

    rejected = [events(5 + d / 10, "gallery", source_id="test_rejected_school") for d in range(4)]
    for e in rejected[:3]:
        client.post(f"/events/{e}/interaction", json={"action": "dislike"}, headers=auth)
    assert "test_rejected_school" not in deck()[:6]


def test_a_reason_speaks_for_the_user_only_as_far_as_their_history_goes():
    """A brand-new user's first glances move the feed a little, and the card may say so,
    but one look is not "you like" and one pass is not "you often pass on"."""
    now = datetime.now(timezone.utc)
    labels = {"in-person": ("general", "In person"), "policy": ("subcategory", "Policy")}

    def words(tag, value, history, own=1.0):
        term = {"part": "taste", "tag": tag, "value": value, "own": own * value, "crowd": (1 - own) * value,
                "evidence": history}
        return ranking.explain([term], labels=labels, start_time=None, now=now)[0]

    first_pass = words("in-person", -0.3, 0.7)
    assert first_pass["kind"] == "held-back" and first_pass["summary"].startswith("You've passed over ")
    assert "first guess" in first_pass["detail"]
    assert words("in-person", -0.3, 2.1)["summary"].startswith("You often pass on ")       # three passes
    long_look = words("policy", 0.4, 0.4)
    assert long_look["kind"] == "for-you" and long_look["summary"].startswith("You've shown some interest in ")
    assert words("policy", 0.4, 1.0)["summary"].startswith("You like ")                    # a heart
    # The crowd's share speaks for the crowd, however little the user has done.
    assert words("policy", 0.4, 0.4, own=0.2)["summary"].startswith("Popular here: ")
    assert words("in-person", -0.3, 0.0, own=0.0)["summary"].startswith("Rarely saved here: ")
