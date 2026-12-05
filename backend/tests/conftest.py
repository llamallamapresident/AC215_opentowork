"""Shared test setup.

These tests talk to a real Postgres, unlike llm-service's, which need no
network. Auth is almost entirely about what the database enforces -- the
UNIQUE constraint on email, the foreign key on interactions -- and mocking
psycopg would test the mock rather than the behaviour we care about.

The tests never touch the database DATABASE_URL names: they run in a sibling database
with `_test` on its name (yardbird -> yardbird_test), on the same server, created and
migrated here before anything else. The suite makes hundreds of accounts and events, and
before 2026-12-04 they piled up in the dev database, where the crowd's tastes and
"Popular on campus" read them as real students. `docker compose up -d postgres` provides
the server on localhost:5432; its user may create databases.
"""
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def _test_database(url: str) -> tuple[str, str]:
    """The `_test` sibling of the database `url` names: (its URL, its name)."""
    parts = urlsplit(url)
    name = parts.path.lstrip("/") or "yardbird"
    if not name.endswith("_test"):
        name += "_test"
    return urlunsplit(parts._replace(path="/" + name)), name


def _use_test_database() -> None:
    """Point DATABASE_URL at the `_test` database, creating and migrating it first."""
    url, name = _test_database(os.environ.get("DATABASE_URL", "postgresql://yardbird:yardbird@localhost:5432/yardbird"))
    server = urlunsplit(urlsplit(url)._replace(path="/postgres"))
    with psycopg.connect(server, autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    os.environ["DATABASE_URL"] = url
    # A subprocess, so alembic's logging setup cannot reconfigure the suite's loggers.
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True,
                   capture_output=True, env={**os.environ, "DATABASE_URL": url})


_use_test_database()

# Never real email or WhatsApp from a test: app.main loads the nearest .env, which on a
# developer's machine is the root one with the real Gmail password and Meta token. An empty
# value set here wins (load_dotenv does not override what is already set); the tests that
# send use a fake mailer and a fake Graph API (test_digest.py, test_whatsapp.py).
for _key in ("SMTP_URL", "SMTP_PASSWORD", "WHATSAPP_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN",
             "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_BUSINESS_NUMBER", "WHATSAPP_BUSINESS_ACCOUNT_ID",
             "TUNNEL_METRICS_URL", "TUNNEL_IS_PUBLIC_URL"):
    os.environ[_key] = ""
# At least 32 bytes, matching what HMAC-SHA256 wants, so the suite runs clean.
os.environ.setdefault("JWT_SECRET", "test-only-secret-at-least-32-bytes-long")
# Keep the suite fast: Argon2 is deliberately slow, and these tests hash a lot.
os.environ.setdefault("JWT_EXPIRE_MINUTES", "60")

from fastapi.testclient import TestClient  # noqa: E402

from app import db, taxonomy  # noqa: E402
from app.main import app  # noqa: E402

# The app syncs the taxonomy in its lifespan handler, which TestClient only
# runs when used as a context manager. Do it once here instead, so the tags
# table matches contracts/taxonomy.json whatever the database held before.
with db.connect() as _conn:
    taxonomy.sync(_conn)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def email():
    """A fresh address per test, so a rerun never collides with leftover rows."""
    return f"test-{uuid.uuid4().hex[:12]}@example.com"


@pytest.fixture
def username():
    """A fresh handle per test, inside the 3-20 character rule."""
    return f"u{uuid.uuid4().hex[:11]}"


@pytest.fixture
def registered(client, email, username):
    """An account that already exists. Returns (email, password, token)."""
    password = "correct-horse-battery"
    response = client.post(
        "/auth/register", json={"email": email, "username": username, "password": password}
    )
    assert response.status_code == 201, response.text
    return email, password, response.json()["token"]


@pytest.fixture
def auth(registered):
    _, _, token = registered
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_header_for():
    """Bearer header for a token the test just obtained."""
    return lambda token: {"Authorization": f"Bearer {token}"}


@pytest.fixture
def registered_with_username(client, email, username):
    """An account that exists; returns its username, for conflict tests."""
    response = client.post(
        "/auth/register", json={"email": email, "username": username, "password": "a-good-password"}
    )
    assert response.status_code == 201, response.text
    return username


# Events for one test, deleted afterwards, so test rows never show up in the app's
# feed when the suite runs against the dev database. Shared by every suite that needs
# an event to act on.
def make_event(days_from_now: float, **overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=days_from_now)
    event = {
        "source_id": "test_source",
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Test event",
        "start_time": start.isoformat(),
        "end_time": (start + timedelta(hours=1)).isoformat(),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }
    event.update(overrides)
    return event


@pytest.fixture
def make_events():
    """Insert events for one test and delete them afterwards, so test rows never
    show up in the app's feed when the suite runs against the dev database."""
    ids = []

    def _make(*days_from_now):
        with db.connect() as conn:
            for days in days_from_now:
                event = make_event(days)
                db.upsert_event(conn, event)
                row = conn.execute(
                    "SELECT id FROM events WHERE source_id = %s AND external_id = %s",
                    (event["source_id"], event["external_id"]),
                ).fetchone()
                ids.append(row["id"])
        return ids[-len(days_from_now):]

    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))


@pytest.fixture
def other_auth(client):
    email = f"other-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}
