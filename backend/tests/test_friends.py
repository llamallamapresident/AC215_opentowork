"""Mutual friendships: asking, accepting, and the ways a pair comes apart."""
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


def test_asking_twice_is_409(client, account):
    _, a = account()
    b_name, _ = account()
    client.post(f"/friends/{b_name}", headers=a)
    response = client.post(f"/friends/{b_name}", headers=a)
    assert response.status_code == 409 and "asked" in response.json()["detail"]


def test_asking_an_existing_friend_is_409(client, account):
    a_name, a = account()
    b_name, b = account()
    client.post(f"/friends/{b_name}", headers=a)
    client.post(f"/friends/{a_name}", headers=b)
    response = client.post(f"/friends/{b_name}", headers=a)
    assert response.status_code == 409 and "already friends" in response.json()["detail"]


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
    assert client.get("/users/search", params={"q": "x"}).status_code == 401
    assert client.post("/friends/someone").status_code == 401
    assert client.delete("/friends/someone").status_code == 401
