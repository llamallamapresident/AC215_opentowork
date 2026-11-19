"""Registration, login, and the bearer-token dependency."""
import uuid

import pytest

from app import db, security


# --- register ---------------------------------------------------------------

def test_register_returns_201_and_a_usable_token(client, email):
    response = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"})
    assert response.status_code == 201
    token = response.json()["token"]
    # The spec says the token works immediately, with no separate login step.
    assert client.get("/feed", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_register_rejects_a_duplicate_email_with_409(client, registered):
    email, password, _ = registered
    response = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": password})
    assert response.status_code == 409
    assert "detail" in response.json()


def test_duplicate_check_ignores_case(client, email, username):
    first = {"email": email, "username": username, "password": "a-good-password"}
    assert client.post("/auth/register", json=first).status_code == 201
    # A different username, so only the email can be the conflict.
    response = client.post(
        "/auth/register",
        json={"email": email.upper(), "username": f"{username}b", "password": "a-good-password"},
    )
    assert response.status_code == 409, "emails are lowercased before storage, so Foo@x and foo@x are one account"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": "a-good-password"},
        {"email": "someone@example.com", "password": "short"},
        {"email": "someone@example.com"},
        {"password": "a-good-password"},
    ],
)
def test_register_validates_the_body(client, payload):
    assert client.post("/auth/register", json=payload).status_code == 422


def test_password_is_never_stored_in_plaintext(client, email):
    password = "a-good-password"
    client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": password})
    with db.connect() as conn:
        user = db.get_user_by_email(conn, email)
    assert password not in user["password_hash"]
    assert user["password_hash"].startswith("$argon2id$")


# --- login ------------------------------------------------------------------

def test_login_returns_a_token(client, registered):
    email, password, _ = registered
    response = client.post("/auth/login", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": password})
    assert response.status_code == 200
    assert security.user_id_from_token(response.json()["token"]) is not None


def test_login_is_case_insensitive_on_email(client, registered):
    email, password, _ = registered
    assert client.post("/auth/login", json={"email": email.upper(), "password": password}).status_code == 200


def test_wrong_password_is_401(client, registered):
    email, _, _ = registered
    response = client.post("/auth/login", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "wrong-password"})
    assert response.status_code == 401


def test_unknown_email_is_401_with_the_same_message_as_a_wrong_password(client, registered, email):
    known, _, _ = registered
    wrong_password = client.post("/auth/login", json={"email": known, "username": known.split("@")[0].replace("-", "")[:20], "password": "wrong-password"})
    no_account = client.post("/auth/login", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "wrong-password"})
    assert no_account.status_code == wrong_password.status_code == 401
    # Identical responses: nobody can use login to discover which emails exist.
    assert no_account.json() == wrong_password.json()


def test_the_seeded_demo_user_cannot_be_logged_into(client):
    """Its password_hash is NULL, so no password can ever match."""
    response = client.post("/auth/login", json={"email": "demo@example.com", "password": "a-good-password"})
    assert response.status_code == 401


# --- the dependency ---------------------------------------------------------

@pytest.mark.parametrize("headers", [
    {},  # no Authorization header at all
    {"Authorization": "Bearer "},
    {"Authorization": "Bearer not-a-jwt"},
    {"Authorization": "some-token-without-the-scheme"},
    {"Authorization": "Basic dXNlcjpwYXNz"},
])
def test_protected_routes_reject_bad_credentials_with_401(client, headers):
    assert client.get("/feed", headers=headers).status_code == 401


def test_a_token_signed_with_another_secret_is_rejected(client, monkeypatch):
    import jwt
    forged = jwt.encode({"sub": "1"}, "not-our-secret", algorithm="HS256")
    assert client.get("/feed", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_an_expired_token_is_rejected(client, registered, monkeypatch):
    monkeypatch.setattr(security, "JWT_EXPIRE_MINUTES", -1)
    expired = security.create_access_token(1)
    assert client.get("/feed", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_a_token_for_a_deleted_user_is_rejected(client):
    token = security.create_access_token(999_999_999)
    assert client.get("/feed", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# --- interactions are attributed to the caller ------------------------------

def test_interaction_is_recorded_for_the_caller_not_a_demo_user(client, auth, registered):
    email, _, _ = registered
    with db.connect() as conn:
        event_id = conn.execute("SELECT id FROM events ORDER BY id LIMIT 1").fetchone()
        user = db.get_user_by_email(conn, email)
    if event_id is None:
        pytest.skip("no events ingested; run the extractor first")

    assert client.post(f"/events/{event_id['id']}/interaction", json={"action": "like"}, headers=auth).status_code == 204

    with db.connect() as conn:
        row = conn.execute(
            "SELECT user_id FROM interactions WHERE user_id = %s AND event_id = %s",
            (user["id"], event_id["id"]),
        ).fetchone()
    assert row is not None, "the row must belong to the caller, not the seeded demo user"


def test_interaction_on_an_unknown_event_is_404_not_500(client, auth):
    response = client.post("/events/999999999/interaction", json={"action": "like"}, headers=auth)
    assert response.status_code == 404


def test_interaction_rejects_an_unknown_action(client, auth):
    assert client.post("/events/1/interaction", json={"action": "love"}, headers=auth).status_code == 422


# --- public routes stay public ----------------------------------------------

def test_health_needs_no_token(client):
    assert client.get("/health").status_code == 200


def test_ingest_needs_no_token(client):
    """The spec marks ingest `security: []`; it gets a service credential later."""
    response = client.post("/api/v1/events/ingest", json=[])
    assert response.status_code == 200


# --- health ------------------------------------------------------------------

def test_health_reports_503_when_the_database_is_unreachable(client, monkeypatch):
    """A process that is up but cannot reach Postgres is not healthy: every
    other route would fail. The compose healthcheck depends on this."""
    def refuse(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(db, "connect", refuse)
    response = client.get("/health")
    assert response.status_code == 503
    assert "detail" in response.json()


def test_health_does_not_leak_the_connection_string(client, monkeypatch):
    """DATABASE_URL carries credentials; the real error belongs in the log."""
    def refuse(*args, **kwargs):
        raise OSError("could not connect to postgresql://yardbird:yardbird@db:5432/yardbird")

    monkeypatch.setattr(db, "connect", refuse)
    assert "yardbird" not in client.get("/health").text


# --- usernames ---------------------------------------------------------------

def test_register_requires_a_username(client, email):
    """The handle is part of creating an account, not an optional extra."""
    response = client.post("/auth/register", json={"email": email, "password": "a-good-password"})
    assert response.status_code == 422
    assert any(e["loc"][-1] == "username" for e in response.json()["detail"])


def test_the_username_comes_back_from_me(client, email, username, auth_header_for):
    token = client.post("/auth/register", json={
        "email": email, "username": username, "password": "a-good-password"}).json()["token"]
    me = client.get("/me", headers=auth_header_for(token)).json()
    assert me["username"] == username
    assert me["email"] == email


def test_a_username_is_stored_lowercased(client, email, username, auth_header_for):
    """Simon and simon are one account, the same rule email follows."""
    token = client.post("/auth/register", json={
        "email": email, "username": username.upper(), "password": "a-good-password"}).json()["token"]
    assert client.get("/me", headers=auth_header_for(token)).json()["username"] == username


def test_a_taken_username_is_409_and_says_so(client, registered_with_username):
    # A fresh email, so the username is the only thing that can conflict.
    response = client.post("/auth/register", json={
        "email": f"other-{uuid.uuid4().hex[:12]}@example.com",
        "username": registered_with_username, "password": "a-good-password"})
    assert response.status_code == 409
    assert "username" in response.json()["detail"].lower(), "the message must distinguish it from a taken email"


def test_a_taken_username_is_409_whatever_the_case(client, registered_with_username):
    response = client.post("/auth/register", json={
        "email": f"other-{uuid.uuid4().hex[:12]}@example.com",
        "username": registered_with_username.upper(), "password": "a-good-password"})
    assert response.status_code == 409


@pytest.mark.parametrize("bad", [
    "ab",                      # too short
    "a" * 21,                  # too long
    "has space",
    "has-hyphen",
    "has.dot",
    "émile",                   # not ASCII
    "",
])
def test_a_malformed_username_is_422(client, email, bad):
    response = client.post("/auth/register", json={
        "email": email, "username": bad, "password": "a-good-password"})
    assert response.status_code == 422


@pytest.mark.parametrize("reserved", ["admin", "Admin", "support", "api", "yardbird", "me", "plans"])
def test_reserved_usernames_are_refused(client, email, reserved):
    """So no account can be mistaken for the app or for staff, or for a path under
    /friends/ (GET /friends/plans)."""
    response = client.post("/auth/register", json={
        "email": email, "username": reserved, "password": "a-good-password"})
    assert response.status_code == 422


def test_the_database_refuses_a_bad_username_too(client):
    """The CHECK in migration 0018: no code path can write a malformed handle."""
    import psycopg
    from app import db
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.connect() as conn:
            conn.execute("INSERT INTO users (email, username) VALUES (%s, %s)",
                         ("check-test@example.com", "Not A Handle"))


# --- changing a username -----------------------------------------------------

def test_a_user_can_change_their_username(client, auth, username):
    new = f"{username[:18]}_2"
    assert client.patch("/me", json={"username": new}, headers=auth).json()["username"] == new
    assert client.get("/me", headers=auth).json()["username"] == new


def test_the_new_username_is_lowercased(client, auth, username):
    new = f"{username[:18]}_2"
    assert client.patch("/me", json={"username": new.upper()}, headers=auth).json()["username"] == new


def test_setting_the_same_username_again_succeeds(client, auth, username):
    """It is the same row, so the unique index sees no conflict."""
    assert client.patch("/me", json={"username": username}, headers=auth).status_code == 200


def test_changing_to_a_taken_username_is_409(client, auth):
    # A second account of this test's own, so it does not share the `auth` fixture's.
    other = f"u{uuid.uuid4().hex[:11]}"
    assert client.post("/auth/register", json={
        "email": f"other-{uuid.uuid4().hex[:12]}@example.com",
        "username": other, "password": "a-good-password"}).status_code == 201
    response = client.patch("/me", json={"username": other}, headers=auth)
    assert response.status_code == 409
    assert "taken" in response.json()["detail"].lower()


@pytest.mark.parametrize("bad", ["ab", "a" * 21, "has space", "admin", "plans", ""])
def test_changing_to_a_malformed_or_reserved_username_is_422(client, auth, bad):
    assert client.patch("/me", json={"username": bad}, headers=auth).status_code == 422


def test_changing_a_username_needs_a_token(client):
    assert client.patch("/me", json={"username": "whoever"}).status_code == 401


def test_the_old_username_is_free_after_a_change(client, auth, username, email):
    """Documents the choice: the handle is released at once, not reserved."""
    new = f"{username[:18]}_2"
    assert client.patch("/me", json={"username": new}, headers=auth).status_code == 200
    taken_again = client.post("/auth/register", json={
        "email": f"someone-{uuid.uuid4().hex[:12]}@example.com",
        "username": username, "password": "a-good-password"})
    assert taken_again.status_code == 201


def test_changing_a_username_does_not_invalidate_the_token(client, auth, username):
    """The token carries the user id, never the handle, so the session survives."""
    client.patch("/me", json={"username": f"{username[:18]}_2"}, headers=auth)
    assert client.get("/feed", headers=auth).status_code == 200
