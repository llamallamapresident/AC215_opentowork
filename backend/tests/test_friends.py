"""Mutual friendships: asking, accepting, the ways a pair comes apart, the request badge on
GET /me, and what friends are going to (on cards, and as GET /friends/plans)."""
import uuid

import pytest

from app import db


@pytest.fixture
def account(client):
    """Make an account; returns (username, auth header). Call it as many times as needed."""
    def _make():
        username = f"u{uuid.uuid4().hex[:11]}"
        token = client.post("/auth/register", json={
            "email": f"friend-{uuid.uuid4().hex[:12]}@example.com",
            "username": username,
            "password": "a-good-password"}).json()["token"]
        return username, {"Authorization": f"Bearer {token}"}
    return _make


def friends_of(client, auth):
    return [f["username"] for f in client.get("/friends", headers=auth).json()]


def requests_of(client, auth):
    body = client.get("/friends/requests", headers=auth).json()
    return ([u["username"] for u in body["incoming"]], [u["username"] for u in body["outgoing"]])


# --- asking and accepting ----------------------------------------------------

def test_a_request_is_pending_until_the_other_side_accepts(client, account):
    a_name, a = account()
    b_name, b = account()

    assert client.post(f"/friends/{b_name}", headers=a).json()["status"] == "pending"
    assert friends_of(client, a) == [] and friends_of(client, b) == []
    assert requests_of(client, a) == ([], [b_name])
    assert requests_of(client, b) == ([a_name], [])

    assert client.post(f"/friends/{a_name}", headers=b).json()["status"] == "accepted"
    assert friends_of(client, a) == [b_name]
    assert friends_of(client, b) == [a_name]
    assert requests_of(client, a) == ([], []) and requests_of(client, b) == ([], [])


def test_adding_someone_who_already_asked_you_accepts(client, account):
    """Pressing Add on a pending request means yes, not a second request."""
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    assert client.post(f"/friends/{a_name}", headers=b).json()["status"] == "accepted"


def test_a_request_that_crosses_theirs_accepts_it(client, account, monkeypatch):
    """Both press Add at once: the read sees no row, the other side's INSERT lands
    first, and ours hits the primary key. It must accept, not fail the request."""
    a_name, a = account()
    b_name, b = account()
    assert client.post(f"/friends/{a_name}", headers=b).json()["status"] == "pending"

    real, reads = db.friendship, []

    def stale_first_read(conn, me, other):
        reads.append(1)
        return None if len(reads) == 1 else real(conn, me, other)

    monkeypatch.setattr(db, "friendship", stale_first_read)
    response = client.post(f"/friends/{b_name}", headers=a)
    monkeypatch.undo()
    assert response.status_code == 200 and response.json()["status"] == "accepted"
    assert friends_of(client, a) == [b_name]


def test_asking_twice_is_409(client, account):
    """In words the Social page can show as they are."""
    _, a = account()
    b_name, _ = account()
    client.post(f"/friends/{b_name}", headers=a)
    response = client.post(f"/friends/{b_name}", headers=a)
    assert response.status_code == 409 and response.json()["detail"] == "You already asked them"


def test_asking_an_existing_friend_is_409(client, account):
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    client.post(f"/friends/{a_name}", headers=b)
    response = client.post(f"/friends/{b_name}", headers=a)
    assert response.status_code == 409 and response.json()["detail"] == "You're already friends"


def test_you_cannot_add_yourself(client, account):
    name, auth = account()
    assert client.post(f"/friends/{name}", headers=auth).status_code == 422


def test_adding_an_unknown_username_is_404(client, account):
    _, auth = account()
    assert client.post("/friends/nobody_at_all", headers=auth).status_code == 404


def test_friendship_is_the_same_from_either_side(client, account):
    """One row per pair, so neither direction is privileged."""
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    client.post(f"/friends/{a_name}", headers=b)
    assert friends_of(client, a) == [b_name] and friends_of(client, b) == [a_name]


# --- coming apart ------------------------------------------------------------

def test_declining_removes_the_request_and_makes_nobody_a_friend(client, account):
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    assert client.delete(f"/friends/{a_name}", headers=b).status_code == 204
    assert requests_of(client, a) == ([], []) and requests_of(client, b) == ([], [])
    assert friends_of(client, a) == []


def test_the_asker_can_cancel_their_own_request(client, account):
    _, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    assert client.delete(f"/friends/{b_name}", headers=a).status_code == 204
    assert requests_of(client, b) == ([], [])


def test_unfriending_is_the_same_call_and_cuts_both_sides(client, account):
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    client.post(f"/friends/{a_name}", headers=b)
    assert client.delete(f"/friends/{b_name}", headers=a).status_code == 204
    assert friends_of(client, a) == [] and friends_of(client, b) == []


def test_removing_nothing_is_still_204(client, account):
    """Pressing it twice is not an error."""
    _, a = account()
    b_name, _ = account()
    assert client.delete(f"/friends/{b_name}", headers=a).status_code == 204
    assert client.delete(f"/friends/{b_name}", headers=a).status_code == 204


def test_a_declined_request_can_be_sent_again(client, account):
    """Nothing records a refusal; blocking is a separate feature."""
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    client.delete(f"/friends/{a_name}", headers=b)
    assert client.post(f"/friends/{b_name}", headers=a).json()["status"] == "pending"


# --- finding people ----------------------------------------------------------

def test_search_finds_by_username_prefix_and_never_the_caller(client, account):
    name, auth = account()
    other, _ = account()
    assert [u["username"] for u in client.get("/users/search", params={"q": other}, headers=auth).json()] == [other]
    assert client.get("/users/search", params={"q": name}, headers=auth).json() == []


def test_search_takes_an_underscore_literally(client, account):
    """`_` is a LIKE wildcard, so "x_" must not also find "xa..."."""
    _, auth = account()
    base = f"s{uuid.uuid4().hex[:10]}"
    for name in (f"{base}ab", f"{base}_b"):
        client.post("/auth/register", json={
            "email": f"{name}@example.com", "username": name, "password": "a-good-password"})
    found = client.get("/users/search", params={"q": f"{base}_"}, headers=auth).json()
    assert [u["username"] for u in found] == [f"{base}_b"]


def test_search_says_how_you_stand_with_each_result(client, account):
    _, a = account()
    b_name, b = account()

    found = client.get("/users/search", params={"q": b_name}, headers=a).json()[0]
    assert (found["friendship"], found["direction"]) == ("none", None)

    client.post(f"/friends/{b_name}", headers=a)
    found = client.get("/users/search", params={"q": b_name}, headers=a).json()[0]
    assert (found["friendship"], found["direction"]) == ("pending", "outgoing")

    mirror = client.get("/users/search", params={"q": b_name}, headers=b)  # b searching for b: excluded
    assert mirror.json() == []

    client.post(f"/friends/{list(client.get('/friends/requests', headers=b).json()['incoming'])[0]['username']}", headers=b)
    found = client.get("/users/search", params={"q": b_name}, headers=a).json()[0]
    assert found["friendship"] == "accepted"


def test_search_never_returns_an_email(client, account):
    """A username is public; the login address is not."""
    _, auth = account()
    other, _ = account()
    found = client.get("/users/search", params={"q": other}, headers=auth).json()[0]
    assert set(found) == {"id", "username", "friendship", "direction"}


def test_friends_lists_never_return_an_email(client, account):
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    assert set(client.get("/friends/requests", headers=b).json()["incoming"][0]) == {"id", "username"}
    client.post(f"/friends/{a_name}", headers=b)
    assert set(client.get("/friends", headers=a).json()[0]) == {"id", "username"}


# --- the database keeps the invariants ---------------------------------------

def test_the_pair_cannot_be_stored_twice(client, account):
    """One row per pair, whichever way round it is written."""
    import psycopg
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    with db.connect() as conn:
        a_id = db.get_user_by_username(conn, a_name)["id"]
        b_id = db.get_user_by_username(conn, b_name)["id"]
        lo, hi = db.pair(a_id, b_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO friendships (user_lo, user_hi, requested_by, status) VALUES (%s, %s, %s, 'pending')",
                (lo, hi, lo))


def test_a_third_party_cannot_be_the_requester(client, account):
    """CHECK (requested_by IN (user_lo, user_hi))."""
    import psycopg
    a_name, _ = account()
    b_name, _ = account()
    c_name, _ = account()
    with db.connect() as conn:
        ids = [db.get_user_by_username(conn, n)["id"] for n in (a_name, b_name, c_name)]
    lo, hi = db.pair(ids[0], ids[1])
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO friendships (user_lo, user_hi, requested_by, status) VALUES (%s, %s, %s, 'pending')",
                (lo, hi, ids[2]))


def test_every_friend_route_needs_a_token(client):
    assert client.get("/friends").status_code == 401
    assert client.get("/friends/requests").status_code == 401
    assert client.get("/friends/plans").status_code == 401
    assert client.get("/users/search", params={"q": "x"}).status_code == 401
    assert client.post("/friends/someone").status_code == 401
    assert client.delete("/friends/someone").status_code == 401


# --- the request badge -------------------------------------------------------

def incoming(client, auth):
    return client.get("/me", headers=auth).json()["incoming_requests"]


def test_me_counts_the_requests_waiting_on_you(client, account):
    a_name, a = account()
    b_name, b = account()
    c_name, c = account()
    assert incoming(client, a) == 0
    client.post(f"/friends/{a_name}", headers=b)
    client.post(f"/friends/{a_name}", headers=c)
    client.post(f"/friends/{c_name}", headers=b)    # c, the newer account, is that pair's user_hi
    assert incoming(client, a) == 2 and incoming(client, c) == 1
    assert incoming(client, b) == 0, "your own unanswered requests are not waiting on you"
    client.post(f"/friends/{b_name}", headers=a)    # accept
    assert incoming(client, a) == 1
    client.delete(f"/friends/{c_name}", headers=a)  # decline
    assert incoming(client, a) == 0 and incoming(client, b) == 0 and incoming(client, c) == 1


def test_only_get_me_carries_the_count(client, account):
    """Optional on User: PATCH /me and the admin's list of accounts leave it out."""
    name, auth = account()
    changed = client.patch("/me", json={"username": name}, headers=auth)
    assert changed.status_code == 200 and "incoming_requests" not in changed.json()
    with db.connect() as conn:
        db.set_user_role(conn, db.get_user_by_username(conn, name)["id"], "admin")
    users = client.get("/admin/users", headers=auth).json()
    assert users and not any("incoming_requests" in u for u in users)


# --- friends going to an event -----------------------------------------------

def befriend(client, a_auth, a_name, b_auth, b_name):
    client.post(f"/friends/{b_name}", headers=a_auth)
    client.post(f"/friends/{a_name}", headers=b_auth)


def card(client, auth, event_id):
    body = client.get("/feed", headers=auth).json()
    return next(e for e in body["events"] if e["id"] == event_id)


def test_a_friend_going_shows_on_the_card(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    assert [f["username"] for f in card(client, a, event_id)["friends_going"]] == [b_name]


def test_a_stranger_going_does_not(client, account, make_events):
    """The headcount counts everyone; the friend list is only friends."""
    (event_id,) = make_events(3)
    _, a = account()
    _, b = account()
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    c = card(client, a, event_id)
    assert c["going_count"] == 1 and c["friends_going"] == []


def test_a_friend_who_is_only_interested_does_not(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "interested"}, headers=b)
    assert card(client, a, event_id)["friends_going"] == []


def test_unfriending_takes_them_off_the_card(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    client.delete(f"/friends/{b_name}", headers=a)
    assert card(client, a, event_id)["friends_going"] == []


def test_a_pending_request_is_not_a_friend_yet(client, account, make_events):
    (event_id,) = make_events(3)
    _, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)  # asked, not accepted
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    assert card(client, a, event_id)["friends_going"] == []


def test_you_are_not_your_own_friend(client, account, make_events):
    (event_id,) = make_events(3)
    _, a = account()
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=a)
    c = card(client, a, event_id)
    assert c["going_count"] == 1 and c["friends_going"] == []


def test_my_list_carries_the_friends_too(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=a)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    saved = client.get("/me/rsvps", headers=a).json()
    entry = next(e for e in saved if e["id"] == event_id)
    assert [f["username"] for f in entry["friends_going"]] == [b_name]
    assert entry["going_count"] == 2


# --- what friends are going to (GET /friends/plans) -----------------------------
#
# The same privacy as the cards: only accepted friends, and only their Going.

def friend_plans(client, auth):
    response = client.get("/friends/plans", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"events"}
    return body["events"]


def friend_plan_ids(client, auth):
    return [e["id"] for e in friend_plans(client, auth)]


def test_plans_is_a_route_not_a_username(client, account):
    _, auth = account()
    assert friend_plans(client, auth) == []
    taken = client.post("/auth/register", json={
        "email": f"plans-{uuid.uuid4().hex[:12]}@example.com", "username": "plans", "password": "a-good-password"})
    assert taken.status_code == 422


def test_what_a_friend_is_going_to_comes_soonest_first_with_your_own_state(client, account, make_events):
    later, sooner = make_events(3, 1)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    for event_id in (later, sooner):
        client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    client.post(f"/events/{later}/rsvp", json={"status": "interested"}, headers=a)
    client.post(f"/events/{sooner}/interaction", json={"action": "like"}, headers=a)
    cards = friend_plans(client, a)
    assert [c["id"] for c in cards] == [sooner, later]
    assert all([f["username"] for f in c["friends_going"]] == [b_name] for c in cards)
    assert {c["id"]: (c["rsvp_status"], c["liked"]) for c in cards} == {
        sooner: ("none", True), later: ("interested", False)}, "the caller's own state, not the friend's"


def test_two_friends_going_is_one_card_naming_both(client, account, make_events):
    (event_id,) = make_events(2)
    a_name, a = account()
    friends = sorted([account(), account()])
    for name, auth in friends:
        befriend(client, a, a_name, auth, name)
        client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    (card,) = friend_plans(client, a)
    assert [f["username"] for f in card["friends_going"]] == [name for name, _ in friends]
    assert set(card["friends_going"][0]) == {"id", "username"}, "never an email"


def test_a_friends_maybe_is_not_a_plan_of_theirs(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "interested"}, headers=b)
    client.post(f"/events/{event_id}/interaction", json={"action": "like"}, headers=b)
    assert friend_plan_ids(client, a) == []


def test_a_pending_request_shares_no_plans_either_way(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)  # asked, not accepted
    for auth in (a, b):
        client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=auth)
    assert friend_plan_ids(client, a) == [] and friend_plan_ids(client, b) == []


def test_unfriending_takes_their_plans_away(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    assert friend_plan_ids(client, a) == [event_id]
    client.delete(f"/friends/{a_name}", headers=b)
    assert friend_plan_ids(client, a) == []


def test_your_own_going_is_not_a_friends_plan(client, account, make_events):
    (event_id,) = make_events(3)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=a)
    assert friend_plan_ids(client, a) == []
    assert friend_plan_ids(client, b) == [event_id], "it is a plan of a's, for a's friends"


def test_hidden_duplicate_and_past_events_are_not_friends_plans(client, account, make_events):
    shown, hidden, copy, past = make_events(1, 2, 3, -2)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    for event_id in (shown, hidden, copy, past):
        client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    with db.connect() as conn:
        db.set_event_hidden(conn, hidden, True)
        db.set_event_duplicate_of(conn, copy, shown)
    assert friend_plan_ids(client, a) == [shown]


def test_what_you_turned_down_is_not_shown_again_until_you_undo_it(client, account, make_events):
    """Not for me leaves a friend's plan out, exactly as the feed leaves the event out:
    only while the caller's latest signal about it is a dislike. The friend still sees it."""
    kept, turned_down = make_events(1, 2)
    a_name, a = account()
    b_name, b = account()
    befriend(client, a, a_name, b, b_name)
    for event_id in (kept, turned_down):
        client.post(f"/events/{event_id}/rsvp", json={"status": "going"}, headers=b)
    client.post(f"/events/{turned_down}/interaction", json={"action": "dislike"}, headers=a)
    assert friend_plan_ids(client, a) == [kept]
    feed = client.get("/feed", params={"sort": "soonest", "limit": 100}, headers=a).json()["events"]
    assert turned_down not in [e["id"] for e in feed], "the same rule as the feed"
    client.post(f"/events/{turned_down}/interaction", json={"action": "skip"}, headers=a)
    assert friend_plan_ids(client, a) == [kept, turned_down], "undoing Not for me brings it back"
    client.post(f"/events/{kept}/interaction", json={"action": "dislike"}, headers=b)
    assert friend_plan_ids(client, a) == [kept, turned_down], "only the caller's own dislike counts"
