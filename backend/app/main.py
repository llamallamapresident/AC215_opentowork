"""STUB: Yardbird backend (FastAPI).

What it stubs: the backend API in contracts/openapi.yaml.
What it does:
    GET  /health                    liveness, used by docker-compose
    POST /auth/register             create an account, return a JWT
    POST /auth/login                exchange credentials for a JWT
    POST /api/v1/events/ingest      validate against contracts/event.schema.json, upsert
    GET  /feed                      every event as an EventCard, newest start_time first
    POST /events/{id}/interaction   record like/dislike/skip for the caller
Auth is real: /feed and /events/{id}/interaction require a bearer token and
act as whoever it identifies. /health and /auth/* are public, and ingest is
public because the spec marks it `security: []`.
What the real version should do: cursor paging and per-user ranking on /feed
(MVP: weight by the sources the user likes); POST/DELETE /events/{id}/rsvp and
GET /me/rsvps, which is what makes `rsvp_status` real instead of always "none";
a service credential on ingest; and POST /ask backed by pgvector plus the LLM
at LLM_BASE_URL.
"""
import json
import os
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jsonschema import Draft202012Validator
from pydantic import BaseModel, EmailStr, Field

load_dotenv()

from . import db, security  # noqa: E402  (both read env vars, so .env must load first)

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))
EVENT_SCHEMA = json.loads((CONTRACTS_DIR / "event.schema.json").read_text(encoding="utf-8"))
event_validator = Draft202012Validator(EVENT_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)

FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")


app = FastAPI(title="Yardbird backend (stub)", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class Interaction(BaseModel):
    action: Literal["like", "dislike", "skip"]


class Credentials(BaseModel):
    email: EmailStr
    # The spec sets the floor at 8. Pydantic turns a shorter one into a 422
    # with the field name, which is the shape contracts/openapi.yaml promises.
    password: str = Field(min_length=8)


class Token(BaseModel):
    token: str


# auto_error=False because the default raises 403 when the Authorization header
# is missing, and the spec says 401 for both missing and invalid. We raise it.
bearer_scheme = HTTPBearer(auto_error=False)


def unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Missing or invalid bearer token")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    """Resolve the caller from the bearer token, or 401.

    The single place that turns a token into a user. Every protected route
    depends on this, so there is one definition of "who is asking".
    """
    if credentials is None:
        raise unauthorized()
    user_id = security.user_id_from_token(credentials.credentials)
    if user_id is None:
        raise unauthorized()
    with db.connect() as conn:
        user = db.get_user_by_id(conn, user_id)
    # A token that is correctly signed but names a deleted account is still a
    # 401: the token is valid, the user is not.
    if user is None:
        raise unauthorized()
    return user


def to_event_card(row: dict) -> dict:
    """events table row -> EventCard from contracts/openapi.yaml."""
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "category": row["category"],
        "start_time": row["start_time"].isoformat(),
        "end_time": row["end_time"].isoformat() if row["end_time"] else None,
        "location_name": row["location_name"],
        "image_url": row["image_url"],
        "source_id": row["source_id"],
        "rsvp_url": row["rsvp_url"],
        "rsvp_status": "none",  # no rsvps table yet
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/register", response_model=Token, status_code=201)
def register(body: Credentials):
    email = body.email.lower()
    password_hash = security.hash_password(body.password)
    try:
        with db.connect() as conn:
            user = db.create_user(conn, email, password_hash)
    except psycopg.errors.UniqueViolation:
        # Relying on the UNIQUE constraint rather than a SELECT-then-INSERT:
        # two simultaneous registrations for the same email cannot both win.
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    return Token(token=security.create_access_token(user["id"]))


@app.post("/auth/login", response_model=Token)
def login(body: Credentials):
    with db.connect() as conn:
        user = db.get_user_by_email(conn, body.email.lower())
    # One message for "no such account" and for "wrong password". Telling them
    # apart would let anyone test which email addresses are registered.
    if user is None or not security.verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return Token(token=security.create_access_token(user["id"]))


@app.post("/api/v1/events/ingest")
def ingest_events(events: list[dict]):
    errors = [
        {"index": i, "path": list(err.absolute_path), "message": err.message}
        for i, event in enumerate(events)
        for err in event_validator.iter_errors(event)
    ]
    if errors:
        raise HTTPException(status_code=422, detail=errors)

    inserted = updated = 0
    with db.connect() as conn:
        for event in events:
            if db.upsert_event(conn, event):
                inserted += 1
            else:
                updated += 1
    return {"inserted": inserted, "updated": updated}


@app.get("/feed")
def get_feed(limit: int = 20, cursor: str | None = None, user: dict = Depends(get_current_user)):
    # limit and cursor are accepted but ignored; the whole table comes back.
    # Ranking does not use `user` yet -- that arrives with source weights.
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM events ORDER BY start_time DESC, id DESC").fetchall()
    return {"events": [to_event_card(r) for r in rows], "next_cursor": None}


@app.post("/events/{event_id}/interaction", status_code=204)
def record_interaction(event_id: int, body: Interaction, user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        # Checked inside the same transaction as the insert, so the event
        # cannot vanish between the two statements.
        if not db.event_exists(conn, event_id):
            raise HTTPException(status_code=404, detail="No event with this id")
        conn.execute(
            "INSERT INTO interactions (user_id, event_id, action) VALUES (%s, %s, %s)",
            (user["id"], event_id, body.action),
        )
    return Response(status_code=204)
