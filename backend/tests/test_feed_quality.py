"""The ranked feed on real-data problems found in review (2026-11-18): a general tag
("evening", "free") counting as much as a topic, cards moved for variety calling
themselves "something different", one event listed twice (by one source or two, on
every card list), a postponed listing recommended, the clock's words, events months
away near the top, a tag on most events given as a reason, keyword labels in lower
case, the feed's size on the wire, and the written profile's lists.

Needs Postgres like the rest of the suite. Profiles are written with db.set_profile, as
PUT /me/profile does after validating them.
"""
import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, persona, ranking

PREFIX = f"q{uuid.uuid4().hex[:6]}-"


def make_event(days_from_now: float, title: str, source_id: str, start: datetime | None = None) -> dict:
    start = start or datetime.now(timezone.utc) + timedelta(days=days_from_now)
    return {
        "source_id": source_id,
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": title,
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
    """events(days, *keywords, tags=(), title=..., source_id=..., start=None) inserts one
    event with those keywords (prefixed, this run's alone) and taxonomy tags; returns its
    id. `events.ids` lists them all. Removed afterwards."""
    ids = []

    def _make(days, *keywords, tags=(), title="Test event", source_id="test_source", start=None):
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, make_event(days, title, source_id, start))
            for word in keywords:
                conn.execute("INSERT INTO keywords (slug, label) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
                             (PREFIX + word, word))
                conn.execute("INSERT INTO event_keywords (event_id, keyword_slug, set_by) VALUES (%s, %s, 'llm')",
                             (event_id, PREFIX + word))
            for tag in tags:
                conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, %s, 'rule')"
                             " ON CONFLICT DO NOTHING", (event_id, tag))
        ids.append(event_id)
        return event_id

    _make.ids = ids
    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM keywords WHERE slug LIKE %s", (PREFIX + "%",))
        conn.execute("DELETE FROM tag_similarity WHERE tag_a LIKE %s OR tag_b LIKE %s", (PREFIX + "%", PREFIX + "%"))
    ranking.clear_caches()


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


def mine(events, uid, fn):
    with db.connect() as conn:
        rows = [r for r in db.feed_rows(conn, uid) if r["id"] in set(events.ids)]
        return fn(conn, rows)


def test_a_general_tag_counts_half_as_much_as_a_topic(client, auth, events, no_crowd):
    """Picked together, Arts & Culture and Evening are equal tastes; in a score the
    general tag counts at MODIFIER_WEIGHT, so an arts event outranks an evening event
    that is about nothing the student picked, and the terms still sum to the score."""
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "tags": ["evening"]})
    arts = events(3, tags=["arts"])
    evening = events(3, tags=["evening"])
    scored = mine(events, uid, lambda conn, rows: ranking.score_rows(conn, uid, rows))
    by_id = {r["id"]: r for r in scored}
    assert [r["id"] for r in scored] == [arts, evening]
    term = lambda r, tag: next(x["weight"] for x in r["reasons"] if x["tags"] == [tag])  # noqa: E731
    assert math.isclose(term(by_id[evening], "evening"), ranking.MODIFIER_WEIGHT * term(by_id[arts], "arts"),
                        rel_tol=1e-3)
    with db.connect() as conn:
        assert math.isclose(ranking.tastes_for(conn, uid)("evening"), ranking.tastes_for(conn, uid)("arts"))
    for r in scored:
        shown = sum(x["weight"] for x in r["reasons"] if x["weight"] is not None)
        assert math.isclose(shown, r["score"], abs_tol=1e-3)


def test_a_card_moved_for_variety_does_not_call_itself_something_different(client, auth, events, no_crowd):
    """`vary` breaks a run of cards resting on the same tastes. The card it pulls up is
    still squarely the student's picked category, so it says only its own reasons; no
    card of a category the profile names is ever "Something different for you"."""
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "sources": ["test_jazz_hall"]})
    run = [events(1 + d / 10, "jazz", tags=["arts"], source_id="test_jazz_hall") for d in range(6)]
    other = events(2, "sculpture", tags=["arts"], source_id="test_gallery")
    ranked = mine(events, uid, lambda conn, rows: ranking.ranked(conn, uid, rows))
    by_score = sorted(ranked, key=lambda r: (-r["score"], r["start_time"], r["id"]))
    order = [r["id"] for r in ranked]
    assert [r["id"] for r in by_score].index(other) - order.index(other) >= 2   # vary did move it
    assert set(order) == set(run) | {other}
    assert not any(x["kind"] == "explore" for r in ranked for x in r["reasons"])
    assert ranked[order.index(other)]["reason"] == "profile"


def test_a_starting_feed_says_it_is_a_mix(client, auth, events, no_crowd):
    """No picks and no evidence: the category spread pulls an academic and a career
    event up between three arts events, and they say they are part of the starting mix,
    not "something different" (there is nothing yet to differ from)."""
    arts = [events(d, tags=["arts"]) for d in (1, 2, 3)]
    academic, career = events(4, tags=["academic"]), events(5, tags=["career"])
    uid = user_id(client, auth)
    ranked = mine(events, uid, lambda conn, rows: ranking.ranked(conn, uid, rows))
    assert [r["id"] for r in ranked] == [arts[0], academic, career, arts[1], arts[2]]
    for r in ranked[1:3]:
        first = r["reasons"][0]
        assert (first["kind"], first["label"]) == ("explore", "A mix to learn your taste")
        assert first["detail"].startswith("Moved up") and first["weight"] is None


def test_one_event_listed_twice_is_one_card(client, auth, events, no_crowd):
    """Same title (case and spacing aside) at the same moment: one card, the copy the
    student saved if they saved one."""
    at = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)
    first = events(0, title="Ashes and Diamonds", start=at)
    second = events(0, title="  ashes and  diamonds", start=at)
    later = events(0, title="Ashes and Diamonds", start=at + timedelta(days=7))   # a second screening stays
    uid = user_id(client, auth)
    ids = mine(events, uid, lambda conn, rows: [r["id"] for r in ranking.ranked(conn, uid, rows)])
    assert sorted(ids) == sorted([first, later])
    client.post(f"/events/{second}/rsvp", headers=auth)
    ids = mine(events, uid, lambda conn, rows: [r["id"] for r in ranking.ranked(conn, uid, rows)])
    assert sorted(ids) == sorted([second, later])
    feed = [c["id"] for c in client.get("/feed", headers=auth).json()["events"] if c["id"] in set(events.ids)]
    assert sorted(feed) == sorted([second, later])


def test_a_called_off_listing_is_never_recommended(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"]})
    off = events(1, tags=["arts"], title="Postponed: A Night of Jazz")
    plain = [events(d, tags=["career"]) for d in (2, 3)]
    ranked = mine(events, uid, lambda conn, rows: ranking.ranked(conn, uid, rows))
    assert [r["id"] for r in ranked][-1] == off and ranked[-1]["match"] == "low"
    assert {r["id"] for r in ranked} == {off, *plain}
    # Saved before it was called off: it stays where the student's saves go, news to them.
    client.post(f"/events/{off}/rsvp", headers=auth)
    ranked = mine(events, uid, lambda conn, rows: ranking.ranked(conn, uid, rows))
    assert ranked[0]["id"] == off


def test_the_clock_speaks_in_campus_days():
    now = datetime(2026, 11, 18, 15, 0, tzinfo=ranking.tagging.LOCAL_TZ)   # 3 pm in Cambridge
    assert ranking._starts(now - timedelta(minutes=5), now) == "Happening now"
    assert ranking._starts(now + timedelta(minutes=40), now) == "Starts within the hour"
    assert ranking._starts(now + timedelta(hours=1, minutes=10), now) == "Starts in 1 hour"
    assert ranking._starts(now + timedelta(hours=4), now) == "Starts in 4 hours"
    assert ranking._starts(now + timedelta(hours=10), now) == "Starts tomorrow"     # 1 am the next day
    assert ranking._starts(now + timedelta(hours=40), now) == "Starts in 2 days"


def test_the_written_profile_names_one_interest_once_and_topics_before_logistics(client, auth, events, no_crowd):
    """Three hearts on film nights: the subcategory and the keywords "film" and "cinema"
    ride together (alike 0.85 in the co-occurrence table), and the evening tag rode along.
    The lists name the film interest once and put the evening after the topics."""
    uid = user_id(client, auth)
    for d in (1, 2, 3):
        e = events(d, "film", "cinema", tags=["film-screening", "evening"])
        client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth)
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        for a, b in ((PREFIX + "film", PREFIX + "cinema"), (PREFIX + "film", "film-screening"),
                     (PREFIX + "cinema", "film-screening")):
            conn.execute("INSERT INTO tag_similarity (tag_a, tag_b, m, as_of) VALUES (%s, %s, 0.85, %s), (%s, %s, 0.85, %s)",
                         (a, b, now, b, a, now))
    ranking.clear_caches()
    with db.connect() as conn:
        who = persona.describe(conn, uid)
    likes = [t["tag"] for t in who.likes]
    film_like = [t for t in likes if t in ("film-screening", PREFIX + "film", PREFIX + "cinema")]
    assert len(film_like) == 1 and "evening" in likes
    leans = next(line for line in who.text.splitlines() if line.startswith("From their activity"))
    assert sum(word in leans for word in ("film events", "events about film", "events about cinema")) == 1
    assert leans.index("evening") > leans.index("film")


def test_twins_across_sources_are_one_card_on_every_list(client, auth, other_auth, events, no_crowd):
    """The Gazette repeats other schools' events, sometimes under another title. One card
    per event everywhere: the specific source's copy, or the one the student decided on,
    and a Not for me on either copy hides both."""
    at = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=3)
    gazette = events(0, title="AI & Political Freedom", source_id="harvard_gazette", start=at)
    seas = events(0, title="AI and Political Freedom", source_id="harvard_seas", start=at)
    other = events(0, title="Bipartisanship and National Security", source_id="harvard_hks", start=at)
    talk_at = at + timedelta(hours=2)
    ocs = events(0, title="Petrie-Flom Center: Social Media on Trial - Neuroscience, Addiction, and the Law",
                 source_id="harvard_ocs", start=talk_at)
    retold = events(0, title="Social Media on Trial: Neuroscience, Addiction, and the Law",
                    source_id="harvard_gazette", start=talk_at)
    mine_ids = set(events.ids)

    def ids(path, **params):
        body = client.get(path, headers=auth, params=params).json()
        return {c["id"] for c in (body["events"] if isinstance(body, dict) else body)} & mine_ids

    def soonest():   # the paged query, every page at once
        with db.connect() as conn:
            return {r["id"] for r in db.feed_rows(conn, uid, limit=100_000)} & mine_ids

    uid = user_id(client, auth)
    assert ids("/feed") == soonest() == {seas, other, ocs}
    # Saved the Gazette's copy: that is the card now, on the feed and in the plans.
    client.post(f"/events/{gazette}/rsvp", headers=auth)
    assert ids("/feed") == {gazette, other, ocs} and ids("/me/plans") == ids("/me/rsvps") == {gazette}
    client.post(f"/events/{seas}/rsvp", headers=auth, json={"status": "interested"})   # both saved: still one
    assert len(ids("/me/plans")) == 1 and len(ids("/me/rsvps")) == 1
    # Asked by id, the other copy comes back marked with the decision, or not at all
    # when both ids are asked.
    client.delete(f"/events/{seas}/rsvp", headers=auth)
    with db.connect() as conn:
        (card,) = db.cards_for(conn, uid, [seas])
        assert (card["id"], card["rsvp_status"], card["twin_of"]) == (seas, "going", gazette)
        assert [c["id"] for c in db.cards_for(conn, uid, [seas, gazette, other])] == [gazette, other]
    # Not for me on the copy the feed does not show hides the other one too.
    client.post(f"/events/{retold}/interaction", json={"action": "dislike"}, headers=auth)
    assert ocs not in ids("/feed") and ocs not in soonest()
    # A friend going to a copy: listed once, as the copy the student decided on.
    friend = user_id(client, other_auth)
    lo, hi = sorted((uid, friend))
    with db.connect() as conn:
        conn.execute("INSERT INTO friendships (user_lo, user_hi, requested_by, status) VALUES (%s, %s, %s, 'accepted')",
                     (lo, hi, lo))
    client.post(f"/events/{seas}/rsvp", headers=other_auth)
    assert ids("/friends/plans") == set()                 # their copy is the one in the student's own plans
    client.post(f"/events/{other}/rsvp", headers=other_auth)
    assert ids("/friends/plans") == {other}


def test_twins_are_titles_that_say_the_same_thing_at_the_same_moment():
    words = db.title_words
    assert db.same_listing(words("AI & Political Freedom"), words("AI and political freedom"))
    assert db.same_listing(words("Entrepreneurship Conference 2026"),
                           words("Entrepreneurship Conference 2026 at Harvard Business School"))
    assert db.same_listing(words("Harvard Climate and Sustainability Expo"),
                           words("Harvard Climate and Sustainability Career Expo"))
    assert not db.same_listing(words("Tour"), words("Tour of Houghton Library"))
    assert not db.same_listing(words("Indonesian Language Class"), words("Chinese Language Class"))
    at = datetime(2026, 12, 1, 19, tzinfo=timezone.utc)
    rows = [{"id": 1, "title": "Film night", "start_time": at},
            {"id": 2, "title": "Film Night", "start_time": at + timedelta(minutes=30)}]
    assert db.twin_groups(rows) == []                     # another time is another screening


def test_a_tag_on_most_events_is_never_a_reason(client, auth, events, no_crowd, monkeypatch):
    """In person rides on most events: it still counts in the score (a student who picked
    it wants fewer online events) but no reason names it."""
    uid = user_id(client, auth)
    set_profile(uid, {"tags": ["in-person"], "categories": ["arts"]})
    e = events(2, tags=["in-person", "arts"])
    monkeypatch.setattr(ranking, "common_tags", lambda conn: frozenset({"in-person"}))
    (row,) = mine(events, uid, lambda conn, rows: ranking.score_rows(conn, uid, rows))
    assert row["id"] == e and not any("in-person" in r["tags"] for r in row["reasons"])
    assert any(r["tags"] == ["arts"] for r in row["reasons"])
    monkeypatch.setattr(ranking, "common_tags", lambda conn: frozenset())
    (plain,) = mine(events, uid, lambda conn, rows: ranking.score_rows(conn, uid, rows))
    assert math.isclose(plain["score"], row["score"], abs_tol=1e-6)
    assert any("in-person" in r["tags"] for r in plain["reasons"])
    # The share itself: every tag on an upcoming event is common at a share of 0, none past
    # 1, and none at all in a catalogue too small to say (this test database's).
    monkeypatch.undo()
    with db.connect() as conn:
        assert ranking.common_tags(conn) == frozenset() or db.tag_counts(conn)
        monkeypatch.setattr(ranking, "UBIQUITOUS_MIN_EVENTS", 1)
        monkeypatch.setattr(ranking, "UBIQUITOUS_SHARE", 0.0)
        assert {"in-person", "arts"} <= ranking.common_tags(conn)
        monkeypatch.setattr(ranking, "UBIQUITOUS_SHARE", 1.01)
        assert ranking.common_tags(conn) == frozenset()


def test_an_event_months_away_waits_its_turn_but_keeps_its_tier(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"]})
    soon = events(3, tags=["arts"])
    far = events(75, tags=["arts"])
    ranked = mine(events, uid, lambda conn, rows: ranking.ranked(conn, uid, rows))
    by_id = {r["id"]: r for r in ranked}
    assert [r["id"] for r in ranked] == [soon, far]
    assert math.isclose(by_id[far]["match_score"], by_id[soon]["match_score"])      # as good a match
    assert by_id[far]["match"] == by_id[soon]["match"] == "top"
    now = datetime.now(timezone.utc)
    clock = by_id[far]["score"] - by_id[far]["match_score"]
    assert clock < 0 and math.isclose(clock, -ranking.horizon_penalty(by_id[far]["start_time"], now), abs_tol=1e-3)
    held = [r for r in by_id[far]["reasons"] if r["kind"] == "soon"]
    assert held and held[0]["weight"] < 0 and held[0]["label"] == "Starts in about 2 months"
    assert ranking.horizon_penalty(now + timedelta(days=20), now) == 0.0


def test_keyword_labels_keep_the_capitals_of_a_name(client, auth):
    """Keywords are stored lower-case. A name the events write capitalized mid-sentence
    gets its capitals back; a plain word that is also written in lower case does not."""
    ranking.clear_caches()
    slug_name, slug_word = PREFIX + "peabody-museum", PREFIX + "physics"
    texts = ["Join us at the Peabody Museum for a tour. Later the Peabody Museum hosts a talk on the "
             "Department of Physics archive.", "A short course on the physics of sound."]
    ids = []
    with db.connect() as conn:
        for text in texts:
            event = make_event(4, "Keyword case", "test_source")
            event["description"] = text
            event_id, _ = db.upsert_event_with_id(conn, event)
            ids.append(event_id)
        for slug, label in ((slug_name, "peabody museum"), (slug_word, "physics")):
            conn.execute("INSERT INTO keywords (slug, label) VALUES (%s, %s)", (slug, label))
            conn.execute("INSERT INTO event_keywords (event_id, keyword_slug, set_by) VALUES (%s, %s, 'llm')",
                         (ids[0], slug))
    try:
        with db.connect() as conn:
            labels = ranking.attribute_labels(conn, [slug_name, slug_word])
        assert labels[slug_name] == ("keyword", "Peabody Museum")
        assert labels[slug_word] == ("keyword", "physics")
        assert ranking.attribute_words(*labels[slug_name]) == "events about Peabody Museum"
    finally:
        with db.connect() as conn:
            conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))
            conn.execute("DELETE FROM keywords WHERE slug = ANY(%s)", ([slug_name, slug_word],))
        ranking.clear_caches()


def test_the_feed_is_compressed_for_a_client_that_accepts_gzip(client, auth, events):
    for d in (2, 3, 4):
        events(d)
    response = client.get("/feed", headers={**auth, "Accept-Encoding": "gzip"})
    assert response.status_code == 200 and response.headers["content-encoding"] == "gzip"
    assert response.json()["events"]                     # decoded as usual
    small = client.get("/me", headers={**auth, "Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers       # under GZIP_MINIMUM_BYTES: sent as it is
