"""Registration, login, and the bearer-token dependency."""
import pytest

from app import db, main, security


# --- register ---------------------------------------------------------------

def test_register_returns_201_and_a_usable_token(client, email):
    response = client.post("/auth/register", json={"email": email, "password": "a-good-password"})
    assert response.status_code == 201
    token = response.json()["token"]
    # The spec says the token works immediately, with no separate login step.
    assert client.get("/feed", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_register_rejects_a_duplicate_email_with_409(client, registered):
    email, password, _ = registered
    response = client.post("/auth/register", json={"email": email, "password": password})
    assert response.status_code == 409
    assert "detail" in response.json()


def test_duplicate_check_ignores_case(client, email):
    assert client.post("/auth/register", json={"email": email, "password": "a-good-password"}).status_code == 201
    response = client.post("/auth/register", json={"email": email.upper(), "password": "a-good-password"})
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
    client.post("/auth/register", json={"email": email, "password": password})
    with db.connect() as conn:
        user = db.get_user_by_email(conn, email)
    assert password not in user["password_hash"]
    assert user["password_hash"].startswith("$argon2id$")


# --- login ------------------------------------------------------------------

def test_login_returns_a_token(client, registered):
    email, password, _ = registered
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    assert security.user_id_from_token(response.json()["token"]) is not None


def test_login_is_case_insensitive_on_email(client, registered):
    email, password, _ = registered
    assert client.post("/auth/login", json={"email": email.upper(), "password": password}).status_code == 200


def test_wrong_password_is_401(client, registered):
    email, _, _ = registered
    response = client.post("/auth/login", json={"email": email, "password": "wrong-password"})
    assert response.status_code == 401


def test_unknown_email_is_401_with_the_same_message_as_a_wrong_password(client, registered, email):
    known, _, _ = registered
    wrong_password = client.post("/auth/login", json={"email": known, "password": "wrong-password"})
    no_account = client.post("/auth/login", json={"email": email, "password": "wrong-password"})
    assert no_account.status_code == wrong_password.status_code == 401
    # Identical responses: nobody can use login to discover which emails exist.
    assert no_account.json() == wrong_password.json()


def test_the_seeded_demo_user_cannot_be_logged_into(client):
    """Its password_hash is NULL, so no password can ever match."""
    response = client.post("/auth/login", json={"email": "demo@example.com", "password": "a-good-password"})
    assert response.status_code == 401


# --- the dependency ---------------------------------------------------------

@pytest.mark.parametrize("headers", [
    {"Authorization": "Bearer "},
    {"Authorization": "Bearer not-a-jwt"},
    {"Authorization": "some-token-without-the-scheme"},
    {"Authorization": "Basic dXNlcjpwYXNz"},
])
def test_protected_routes_reject_bad_credentials_with_401(client, headers):
    """A token that is present but bad is always 401, shim or no shim."""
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


# --- the ALLOW_ANONYMOUS shim ----------------------------------------------
# Temporary. Delete this section together with get_current_user_or_demo once
# the frontend sends a token.

def test_no_header_is_served_as_the_demo_user_while_the_shim_is_on(client, monkeypatch):
    monkeypatch.setattr(main, "ALLOW_ANONYMOUS", True)
    assert client.get("/feed").status_code == 200


def test_no_header_is_401_once_the_shim_is_off(client, monkeypatch):
    monkeypatch.setattr(main, "ALLOW_ANONYMOUS", False)
    assert client.get("/feed").status_code == 401


@pytest.mark.parametrize("header", [
    "Bearer expired-or-forged",
    "Bearer ",
    "some-token-without-the-scheme",
    "Basic dXNlcjpwYXNz",
])
def test_the_shim_never_rescues_a_present_but_unusable_header(client, monkeypatch, header):
    """The dangerous case: an expired or malformed session must not silently
    become the demo user. Only a completely absent header takes the fallback.

    The malformed variants matter because HTTPBearer(auto_error=False) reports
    them identically to a missing header -- as None."""
    monkeypatch.setattr(main, "ALLOW_ANONYMOUS", True)
    assert client.get("/feed", headers={"Authorization": header}).status_code == 401


def test_anonymous_interactions_are_attributed_to_the_demo_user(client, monkeypatch):
    monkeypatch.setattr(main, "ALLOW_ANONYMOUS", True)
    with db.connect() as conn:
        event = conn.execute("SELECT id FROM events ORDER BY id LIMIT 1").fetchone()
        demo = db.get_user_by_email(conn, main.DEMO_USER_EMAIL)
    if event is None:
        pytest.skip("no events ingested; run the extractor first")

    assert client.post(f"/events/{event['id']}/interaction", json={"action": "skip"}).status_code == 204

    with db.connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM interactions WHERE user_id = %s AND event_id = %s AND action = 'skip'",
            (demo["id"], event["id"]),
        ).fetchone()
    assert row is not None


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
