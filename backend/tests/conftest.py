"""Shared test setup.

These tests talk to a real Postgres, unlike llm-service's, which need no
network. Auth is almost entirely about what the database enforces -- the
UNIQUE constraint on email, the foreign key on interactions -- and mocking
psycopg would test the mock rather than the behaviour we care about.

Point DATABASE_URL at a throwaway database. `docker compose up -d postgres`
provides one on localhost:5432.
"""
import os
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("DATABASE_URL", "postgresql://yardbird:yardbird@localhost:5432/yardbird")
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
