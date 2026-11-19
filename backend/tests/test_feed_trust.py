"""What the ranked feed may claim, after the second review round (2026-11-18): a stated
"Less of" holds against looking at a list (review2 D1) and keeps a card out of the top
tiers (P5), an aggregator's name is not a taste (P3), a format counts like a general tag
(P4), the profile page's bars are what a score counts (P6), "Popular on campus" needs
people who saved it (P7), an event for families and kids is not an undergrad's top pick
(P11), and the newcomer slot does not explore with a category of one (P13).

Needs Postgres like the rest of the suite. Profiles are written with db.set_profile, as
PUT /me/profile does after validating them.
"""
import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, ranking

PREFIX = f"t{uuid.uuid4().hex[:6]}-"


def make_event(days_from_now: float, title: str, source_id: str) -> dict:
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


@pytest.fixture(autouse=True)
def no_common_tags(monkeypatch):
    """Which tags ride on most upcoming events depends on whatever else the test database
    holds; pinned to none, so the reasons these tests read are the cards' own."""
    monkeypatch.setattr(ranking, "common_tags", lambda conn: frozenset())


@pytest.fixture
def no_crowd(monkeypatch):
    monkeypatch.setattr(ranking, "population", lambda conn: {})


@pytest.fixture
def events():
    """events(days, *keywords, tags=(), title=..., source_id=...) inserts one event with
    those keywords (prefixed, this run's alone) and taxonomy tags; returns its id.
    `events.ids` lists them all. Removed afterwards."""
    ids = []

    def _make(days, *keywords, tags=(), title=None, source_id="test_source"):
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, make_event(days, title or f"Test event {uuid.uuid4().hex[:8]}",
                                                                   source_id))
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
    ranking.clear_caches()


def register(client) -> dict:
    email = f"trust-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": f"t{uuid.uuid4().hex[:11]}",
                                                "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def set_profile(uid, profile):
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        db.set_profile(conn, uid, profile, now)
        ranking.profile_changed(conn, uid, now)


def post_signals(client, auth, *sigs):
    response = client.post("/signals", json={"signals": [dict(s) for s in sigs]}, headers=auth)
    assert response.status_code == 204, response.text


def feed(client, auth, events):
    """The ranked feed's cards for this test's events, in feed order."""
    mine = set(events.ids)
    return [c for c in client.get("/feed", headers=auth).json()["events"] if c["id"] in mine]


def mine(events, uid, fn):
    with db.connect() as conn:
        rows = [r for r in db.feed_rows(conn, uid) if r["id"] in set(events.ids)]
        return fn(conn, rows)


def asked_fewer(card, words):
    return next((r for r in card["reasons"] if r["label"] == f"You asked for fewer {words}"), None)


# -- D1: looking at a list is not a taste -------------------------------------------------

def test_leaving_catalog_on_screen_never_outvotes_a_less_of_pick(client, auth, events, no_crowd):
    """The reviewer's scenario: Academic picked, Less of: Career, then Catalog's date-sorted
    list left on screen for about a minute, Career Services filling Today and Tomorrow.
    Every career tile on screen reported its impression and ~50 s of dwell. None of it is
    evidence (a tile's place on a list is not the user's choice): the career taste is the
    profile's alone, no career card is a top pick or good match, and each says why."""
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["academic"], "less_categories": ["career"]})
    career = [events(0.3 + i / 10, "recruiting", tags=["career", "info-session"], source_id="test_careers")
              for i in range(10)]
    academic = [events(3 + i, "physics", tags=["academic", "lecture"], source_id="test_physics") for i in range(4)]
    others = [events(4 + i, "gardening", tags=["community"]) for i in range(6)]
    with db.connect() as conn:
        before = ranking.tastes_for(conn, uid)("career")
    assert before < 0
    for position, e in enumerate(career + academic[:2]):
        post_signals(client, auth, {"event_id": e, "kind": "impression", "surface": "catalog", "position": position},
                     {"event_id": e, "kind": "dwell", "ms": 25_000, "surface": "catalog", "position": position},
                     {"event_id": e, "kind": "dwell", "ms": 25_000, "surface": "catalog", "position": position})
    with db.connect() as conn:
        logged = conn.execute("SELECT count(*) AS n FROM event_signals WHERE user_id = %s", (uid,)).fetchone()["n"]
        pairs = conn.execute("SELECT count(*) AS n FROM pair_signals WHERE user_id = %s", (uid,)).fetchone()["n"]
        after = ranking.tastes_for(conn, uid)
        assert ranking.check(conn, uid)["ok"]
    assert logged == 36 and pairs == 0           # logged, never evidence
    assert math.isclose(after("career"), before) and after(PREFIX + "recruiting") == 0.0

    cards = {c["id"]: c for c in feed(client, auth, events)}
    assert all(cards[e]["match"] not in ("top", "good") for e in career)
    assert any(cards[e]["match"] in ("top", "good") for e in academic)
    for e in career:
        said = asked_fewer(cards[e], "career events")
        assert said and said["kind"] == "profile" and said["weight"] < 0
    taste = client.get("/me/taste", headers=auth).json()
    assert "career" in [t["tag"] for t in taste["passes"]]
    assert set(others) <= set(cards)


def test_opening_a_card_from_a_list_still_counts(client, auth, events, no_crowd):
    """What the user does on a list is evidence: opening a card (the panel's `detail`) and
    following its link. The tile's own impression and dwell are not."""
    uid = user_id(client, auth)
    e = events(2, "pottery", tags=["arts"])
    events(3, "anything")
    post_signals(client, auth,
                 {"event_id": e, "kind": "impression", "surface": "catalog", "position": 0},
                 {"event_id": e, "kind": "dwell", "ms": 40_000, "surface": "catalog", "position": 0},
                 {"event_id": e, "kind": "detail", "surface": "panel"},
                 {"event_id": e, "kind": "link", "surface": "panel"})
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM pair_signals WHERE user_id = %s AND event_id = %s", (uid, e)).fetchone()
        assert (row["impressions"], row["dwell_ms"], row["details"], row["links"]) == (0, 0, 1, 1)
        assert row["applied_at"] is not None
        assert ranking.tastes_for(conn, uid)(PREFIX + "pottery") > 0
        assert ranking.check(conn, uid)["ok"]


def test_a_rebuild_recounts_looks_recorded_before_the_rule(client, auth, events, no_crowd):
    """Aggregates written before 2026-11-18 counted every surface. The rebuild re-derives
    them from the raw log under the rule (signals.recount): a pair seen only on a list
    leaves the totals, a pair also seen on the deck keeps the deck's part."""
    uid = user_id(client, auth)
    listed, decked = events(2, "sailing"), events(2, "rowing")
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO event_signals (user_id, event_id, kind, ms, surface, position, created_at) VALUES"
            " (%(u)s, %(a)s, 'impression', NULL, 'catalog', 0, %(t)s), (%(u)s, %(a)s, 'dwell', 60000, 'catalog', 0, %(t)s),"
            " (%(u)s, %(b)s, 'impression', NULL, 'catalog', 1, %(t)s), (%(u)s, %(b)s, 'dwell', 60000, 'catalog', 1, %(t)s),"
            " (%(u)s, %(b)s, 'impression', NULL, 'deck', 0, %(t)s), (%(u)s, %(b)s, 'dwell', 3000, 'deck', 0, %(t)s)",
            {"u": uid, "a": listed, "b": decked, "t": now})
        for e, imps, dwell in ((listed, 1, 60_000), (decked, 2, 63_000)):   # as the old rule summed them
            conn.execute("INSERT INTO pair_signals (user_id, event_id, impressions, dwell_ms, rank_sum, rank_n, first_at, last_at)"
                         " VALUES (%s, %s, %s, %s, 0, 0, %s, %s)", (uid, e, imps, dwell, now, now))
        ranking.rebuild(conn, uid, now)
        rows = {r["event_id"]: r for r in conn.execute("SELECT * FROM pair_signals WHERE user_id = %s", (uid,))}
        assert listed not in rows
        assert (rows[decked]["impressions"], rows[decked]["dwell_ms"]) == (1, 3000)
        assert ranking.check(conn, uid)["ok"]
        assert ranking.tastes_for(conn, uid).weight(PREFIX + "sailing") == 0.0


# -- P5: a "Less of" pick caps the tier -----------------------------------------------------

def test_a_card_the_user_asked_fewer_of_is_never_a_top_pick_until_their_saves_say_so(client, auth, events, no_crowd):
    """Arts picked, Less of: Career fair. An arts career fair scores well on the pick, but
    "Good match" over "You asked for fewer career fair events" contradicts itself: it is
    at best fair. Once the user saves career fairs themselves, their decisions win."""
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "sources": ["test_gallery"], "less_subcategories": ["career-fair"]})
    fair_card = events(2, "design", tags=["arts", "career", "career-fair"], source_id="test_gallery")
    for i in range(8):
        events(3 + i, "ceramics", tags=["arts"])
    events(4, "anything", tags=["community"])
    cards = {c["id"]: c for c in feed(client, auth, events)}
    assert cards[fair_card]["match"] == "fair"
    assert sum(c["match"] == "top" for c in cards.values()) >= 3     # the top places went to others
    assert asked_fewer(cards[fair_card], "career fair events")
    for _ in range(2):
        liked = events(5, "design", tags=["career-fair"])
        client.post(f"/events/{liked}/rsvp", headers=auth)
    cards = {c["id"]: c for c in feed(client, auth, events)}
    assert cards[fair_card]["match"] in ("top", "good")


# -- P3: an aggregator is not a taste -------------------------------------------------------

def test_the_gazette_is_never_a_taste_or_a_reason(client, auth, events, no_crowd):
    """The Gazette's calendar repeats every school's events. Hearts on its films teach a
    taste for films, not for "Harvard Gazette events", and its other listings are scored
    on what they are."""
    agg = sorted(db.AGGREGATOR_SOURCES)[0]
    uid = user_id(client, auth)
    films = [events(1 + i, "cinema", tags=["arts", "film-screening"], source_id=agg) for i in range(3)]
    service = events(2, "choir", tags=["community", "religious-spiritual"], source_id=agg)
    for e in films[:2]:
        client.post(f"/events/{e}/interaction", json={"action": "like"}, headers=auth)
    with db.connect() as conn:
        tastes = ranking.tastes_for(conn, uid)
        assert ranking.SOURCE_PREFIX + agg not in tastes.known() and tastes(PREFIX + "cinema") > 0
        assert ranking.event_bag(conn, service) and not any(t.startswith(ranking.SOURCE_PREFIX)
                                                             for t in ranking.event_bag(conn, service))
        assert ranking.profile_bag({"sources": [agg, "test_gallery"]}) == [ranking.SOURCE_PREFIX + "test_gallery"]
        assert not ranking.has_picks({"sources": [agg]})
    label = ranking.source_label(agg)
    cards = feed(client, auth, events)
    assert not any(label in r["label"] for c in cards for r in c["reasons"])


# -- P4: a format counts like a general tag -------------------------------------------------

def test_a_format_counts_half_as_much_as_a_topic(client, auth, events, no_crowd):
    """Lecture picked as much as Arts & Culture: a lecture can be on anything, so in a
    score it counts at FORMAT_WEIGHT, as the general tags do."""
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "subcategories": ["lecture"]})
    arts = events(3, tags=["arts"])
    lecture = events(3, tags=["lecture"])
    scored = mine(events, uid, lambda conn, rows: ranking.score_rows(conn, uid, rows))
    assert [r["id"] for r in scored] == [arts, lecture]
    by_id = {r["id"]: r for r in scored}
    term = lambda r, tag: next(x["weight"] for x in r["reasons"] if x["tags"] == [tag])  # noqa: E731
    assert math.isclose(term(by_id[lecture], "lecture"), ranking.FORMAT_WEIGHT * term(by_id[arts], "arts"), rel_tol=1e-3)


# -- P6: the profile page's bars are what a score counts --------------------------------------

def test_the_profile_page_draws_a_general_tag_at_its_weight(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "tags": ["evening"]})
    likes = {t["tag"]: t for t in client.get("/me/taste", headers=auth).json()["likes"]}
    assert math.isclose(likes["evening"]["taste"], ranking.MODIFIER_WEIGHT * likes["arts"]["taste"], rel_tol=1e-3)
    assert likes["arts"]["strength"] == 3 and likes["evening"]["strength"] == 2


# -- P11: an event for families and kids ----------------------------------------------------

def test_an_event_for_families_is_not_an_undergrads_top_pick(client, auth, events, no_crowd):
    uid = user_id(client, auth)
    set_profile(uid, {"categories": ["arts"], "tags": ["undergrads"]})
    story = events(2, tags=["arts", "families-kids", "open-to-public"])
    same = events(2, tags=["arts", "open-to-public"])
    for i in range(6):
        events(4 + i, tags=["arts"])
    cards = {c["id"]: c for c in feed(client, auth, events)}
    assert cards[story]["score"] < cards[same]["score"]
    assert cards[story]["match"] not in ("top", "good")
    aimed = next(r for r in cards[story]["reasons"] if r["label"] == "Aimed at families and kids")
    assert aimed["kind"] == "profile" and math.isclose(aimed["weight"], -ranking.AUDIENCE_PENALTY)
    assert math.isclose(sum(r["weight"] for r in cards[story]["reasons"] if r["weight"] is not None),
                        cards[story]["score"], abs_tol=1e-3)
    # A student who says nothing about who they are is not judged by it.
    set_profile(uid, {"categories": ["arts"]})
    cards = {c["id"]: c for c in feed(client, auth, events)}
    assert not any(r["label"] == "Aimed at families and kids" for r in cards[story]["reasons"])


# -- P7 and P13: the exploration slots ------------------------------------------------------

def test_popular_on_campus_means_people_saved_it(client, auth, events, monkeypatch):
    """The crowd's slot (every tenth card) takes the crowd's best event among those at
    least POPULAR_MIN_SAVES people saved, and says how many; an event the crowd's tags
    favour that nobody saved is never "Popular on campus"."""
    uid = user_id(client, auth)
    hot = PREFIX + "trivia"
    monkeypatch.setattr(ranking, "population", lambda conn: {hot: 0.3})
    for d in (1, 1.5, 2):     # the user's own tastes put jazz first and trivia last
        client.post(f"/events/{events(d, 'jazz', tags=['arts'])}/interaction", json={"action": "like"}, headers=auth)
    filler = [events(1 + i / 10, "jazz", tags=["arts"]) for i in range(14)]
    unsaved = events(9, "trivia", tags=["social"])
    saved = events(10, "trivia", tags=["social"])
    for _ in range(ranking.POPULAR_MIN_SAVES):
        client.post(f"/events/{saved}/rsvp", headers=register(client))
    monkeypatch.setattr(ranking, "VARY_WEIGHT", 0.0)    # the variety pass would pull trivia up on its own
    cards = feed(client, auth, events)
    popular = [c for c in cards if any(r["label"] == "Popular on campus" for r in c["reasons"])]
    assert [c["id"] for c in popular] == [saved]
    slot = next(r for r in popular[0]["reasons"] if r["label"] == "Popular on campus")
    assert slot["count"] == ranking.POPULAR_MIN_SAVES and slot["detail"].startswith(
        f"Saved by {ranking.POPULAR_MIN_SAVES} people here.")
    assert unsaved in [c["id"] for c in cards] and filler


def test_the_newcomer_slot_skips_a_category_of_one(client, auth, events, no_crowd):
    """"Something different for you" explores a category with cards to spare: one lone
    wellness event was every user's fifth card."""
    uid = user_id(client, auth)
    liked = events(1, "jazz", tags=["arts"])
    client.post(f"/events/{liked}/interaction", json={"action": "like"}, headers=auth)
    [events(1 + i / 10, "jazz", tags=["arts"]) for i in range(10)]
    lone = events(8, "yoga", tags=["wellness"])
    cards = feed(client, auth, events)
    assert not any(r["kind"] == "explore" for c in cards for r in c["reasons"])
    trio = [events(8 + i / 10, "rowing", tags=["social"]) for i in range(ranking.EXPLORE_MIN_EVENTS)]
    cards = feed(client, auth, events)
    explored = [c["id"] for c in cards if c["reasons"] and c["reasons"][0]["kind"] == "explore"]
    assert explored and set(explored) <= set(trio) and lone not in explored
    assert uid
