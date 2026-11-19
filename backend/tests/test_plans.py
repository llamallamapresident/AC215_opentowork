"""GET /me/plans, Social's "Mine": the events the caller saved (Going or Maybe) or
hearted. And db.cards_for, the same cards fetched by id for callers that hold ids from
earlier. What friends are going to (GET /friends/plans) is about friends, so it lives
in test_friends.py.

Needs Postgres like the rest of the suite. Events come from conftest's make_events,
which removes them afterwards.
"""
import uuid

from app import db, security


def plans(client, auth):
    response = client.get("/me/plans", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"events"}
    return body["events"]


def plan_ids(client, auth):
    return [card["id"] for card in plans(client, auth)]


def uid_of(auth):
    return security.user_id_from_token(auth["Authorization"].removeprefix("Bearer "))


def go(client, auth, event_id, status="going"):
    assert client.post(f"/events/{event_id}/rsvp", json={"status": status}, headers=auth).status_code == 204


def act(client, auth, event_id, action):
    assert client.post(f"/events/{event_id}/interaction", json={"action": action}, headers=auth).status_code == 204


def account(client):
    """Another account; returns (username, auth header)."""
    username = f"u{uuid.uuid4().hex[:11]}"
    token = client.post("/auth/register", json={
        "email": f"plans-{uuid.uuid4().hex[:12]}@example.com", "username": username,
        "password": "a-good-password"}).json()["token"]
    return username, {"Authorization": f"Bearer {token}"}


def befriend(client, a_auth, a_name, b_auth, b_name):
    client.post(f"/friends/{b_name}", headers=a_auth)
    client.post(f"/friends/{a_name}", headers=b_auth)


# -- GET /me/plans ----------------------------------------------------------------------------

def test_a_new_account_has_no_plans(client, auth):
    assert plans(client, auth) == []


def test_going_maybe_and_hearted_events_are_plans_soonest_first(client, auth, make_events):
    hearted, going, maybe, untouched = make_events(3, 1, 2, 0.5)
    go(client, auth, going)
    go(client, auth, maybe, "interested")
    act(client, auth, hearted, "like")
    cards = plans(client, auth)
    assert [c["id"] for c in cards] == [going, maybe, hearted]
    assert {c["id"]: (c["rsvp_status"], c["liked"]) for c in cards} == {
        going: ("going", False), maybe: ("interested", False), hearted: ("none", True)}


def test_a_heart_taken_back_or_turned_down_leaves(client, auth, make_events):
    taken_back, turned_down, kept = make_events(1, 2, 3)
    for event in (taken_back, turned_down, kept):
        act(client, auth, event, "like")
    act(client, auth, taken_back, "skip")
    act(client, auth, turned_down, "dislike")
    assert plan_ids(client, auth) == [kept]


def test_a_saved_event_stays_whatever_the_heart_says(client, auth, make_events):
    """A save is a plan on its own; taking back the heart that came with it leaves the save."""
    (event,) = make_events(2)
    go(client, auth, event)
    act(client, auth, event, "like")
    act(client, auth, event, "skip")
    assert [(c["id"], c["rsvp_status"], c["liked"]) for c in plans(client, auth)] == [(event, "going", False)]


def test_cancelling_the_save_ends_the_plan(client, auth, make_events):
    (event,) = make_events(2)
    go(client, auth, event, "interested")
    client.delete(f"/events/{event}/rsvp", headers=auth)
    assert plans(client, auth) == []


def test_events_that_are_over_are_not_plans(client, auth, make_events):
    past, in_progress, liked_past = make_events(-3, -1 / 48, -2)  # in_progress began 30 minutes ago
    go(client, auth, past)
    go(client, auth, in_progress)
    act(client, auth, liked_past, "like")
    assert plan_ids(client, auth) == [in_progress]


def test_hidden_events_leave_but_duplicates_stay(client, auth, make_events):
    """My list's rule: the user chose that row, so an admin's duplicate mark keeps it."""
    original, saved_copy, hearted_copy, hidden = make_events(1, 1.5, 2, 3)
    go(client, auth, saved_copy)
    act(client, auth, hearted_copy, "like")
    go(client, auth, hidden)
    with db.connect() as conn:
        db.set_event_duplicate_of(conn, saved_copy, original)
        db.set_event_duplicate_of(conn, hearted_copy, original)
        db.set_event_hidden(conn, hidden, True)
    assert plan_ids(client, auth) == [saved_copy, hearted_copy]


def test_plans_are_per_user(client, auth, other_auth, make_events):
    mine, theirs = make_events(1, 2)
    go(client, auth, mine)
    act(client, other_auth, theirs, "like")
    assert plan_ids(client, auth) == [mine]
    assert plan_ids(client, other_auth) == [theirs]


def test_plan_cards_are_whole_cards(client, auth, make_events):
    """The headcount, the friends going and the tag fields, like any card. A plan is not
    ranked, so the ranked feed's score and match are absent or null."""
    (event,) = make_events(2)
    me = client.get("/me", headers=auth).json()["username"]
    friend, friend_auth = account(client)
    befriend(client, auth, me, friend_auth, friend)
    go(client, auth, event)
    go(client, friend_auth, event)
    (card,) = plans(client, auth)
    assert card["going_count"] == 2
    assert [f["username"] for f in card["friends_going"]] == [friend]
    for key in ("categories", "subcategories", "general_tags", "keywords", "tags", "reasons", "source_url"):
        assert key in card, key
    assert card.get("score") is None and card.get("match") is None


def test_plans_need_a_token(client):
    assert client.get("/me/plans").status_code == 401


# -- db.cards_for -----------------------------------------------------------------------------

def test_cards_for_keeps_the_order_given_and_each_id_once(auth, make_events):
    a, b, c = make_events(3, 1, 2)
    with db.connect() as conn:
        assert [r["id"] for r in db.cards_for(conn, uid_of(auth), [c, a, b, a])] == [c, a, b]
        assert db.cards_for(conn, uid_of(auth), []) == []


def test_cards_for_drops_what_could_not_be_shown_now(auth, make_events):
    upcoming, past, hidden, copy = make_events(1, -2, 2, 3)
    with db.connect() as conn:
        db.set_event_hidden(conn, hidden, True)
        db.set_event_duplicate_of(conn, copy, upcoming)
        rows = db.cards_for(conn, uid_of(auth), [past, hidden, 999_999_999, copy, upcoming])
    assert [r["id"] for r in rows] == [upcoming]


def test_cards_for_has_the_feeds_columns_and_says_what_was_turned_down(client, auth, make_events):
    kept, turned_down = make_events(1, 2)
    act(client, auth, turned_down, "dislike")
    uid = uid_of(auth)
    with db.connect() as conn:
        feed = {r["id"]: r for r in db.feed_rows(conn, uid)}
        cards = {r["id"]: r for r in db.cards_for(conn, uid, [kept, turned_down])}
    assert turned_down not in feed, "the feed leaves a dislike out"
    assert set(cards) == {kept, turned_down}, "cards_for keeps it and says so"
    assert cards[turned_down]["disliked"] is True and cards[kept]["disliked"] is False
    assert {k: v for k, v in cards[kept].items() if k != "disliked"} == feed[kept]

    act(client, auth, turned_down, "like")  # Not for me undone: the latest signal wins
    with db.connect() as conn:
        (row,) = db.cards_for(conn, uid, [turned_down])
    assert row["disliked"] is False and row["liked"] is True


def test_cards_for_carries_each_callers_own_state_and_friends(client, auth, make_events):
    (event,) = make_events(2)
    me = client.get("/me", headers=auth).json()["username"]
    friend, friend_auth = account(client)
    befriend(client, auth, me, friend_auth, friend)
    go(client, friend_auth, event)
    go(client, auth, event, "interested")
    with db.connect() as conn:
        (mine,) = db.cards_for(conn, uid_of(auth), [event])
        (theirs,) = db.cards_for(conn, uid_of(friend_auth), [event])
    assert (mine["rsvp_status"], [f["username"] for f in mine["friends_going_json"]]) == ("interested", [friend])
    assert (theirs["rsvp_status"], theirs["friends_going_json"]) == ("going", None), "a Maybe stays private"
    assert mine["going_count"] == theirs["going_count"] == 1
