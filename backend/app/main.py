"""STUB: Yardbird backend (FastAPI).

What it stubs: the backend API in contracts/openapi.yaml.
What it does:
    GET  /health                    liveness, used by docker-compose
    POST /auth/register             create an account, return a JWT
    POST /auth/login                exchange credentials for a JWT
    POST /api/v1/events/ingest      validate against contracts/event.schema.json, upsert
    GET  /feed                      upcoming events the caller has not (last) disliked, soonest first
    POST /events/{id}/interaction   record like/dislike/skip for the caller
    POST /events/{id}/rsvp          save to the caller's list as going or interested
    DELETE /events/{id}/rsvp        remove from the caller's list
    GET  /me/rsvps                  the caller's list, upcoming only, soonest first
Auth is real: every route above except /health and /auth/* acts as whoever the
bearer token identifies. Ingest is public because the spec marks it
`security: []`. The RSVP routes always require a token, even with the shim on.
While ALLOW_ANONYMOUS is on (the default, temporarily), a request with no
Authorization header at all is served as the demo user rather than 401, so the
frontend keeps working until it has a login screen. A bad token is still 401.
What the real version should do: cursor paging and per-user ranking on /feed
(MVP: weight by the sources the user likes); a service credential on ingest;
and POST /ask backed by pgvector plus the LLM at LLM_BASE_URL.
"""
import json
import logging
import os
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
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

# TEMPORARY. While the frontend has no login screen, a request with no
# Authorization header is served as the seeded demo user instead of 401, so
# `docker compose up` still shows a working feed. Set ALLOW_ANONYMOUS=false to
# get the behaviour contracts/openapi.yaml actually specifies.
#
# This must be false before any deployment: with it on, anyone can read the
# feed and write interactions without an account. Delete this flag, and
# get_current_user_or_demo below, once Austin's login ships.
ALLOW_ANONYMOUS = os.environ.get("ALLOW_ANONYMOUS", "true").lower() in {"1", "true", "yes"}
DEMO_USER_EMAIL = "demo@example.com"

logger = logging.getLogger("yardbird.backend")


if ALLOW_ANONYMOUS:
    logger.warning(
        "ALLOW_ANONYMOUS is on: requests without a bearer token are served as %s. "
        "This is a temporary shim for the frontend and MUST be off in deployment.",
        DEMO_USER_EMAIL,
    )

app = FastAPI(title="Yardbird backend (stub)", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class Interaction(BaseModel):
    action: Literal["like", "dislike", "skip"]


class RsvpRequest(BaseModel):
    # Must go is "going", Might go is "interested". No body at all means "going".
    status: Literal["going", "interested"] = "going"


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


def get_current_user_or_demo(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    """get_current_user, but a request with no Authorization header at all
    falls back to the demo user.

    TEMPORARY -- see ALLOW_ANONYMOUS above. Note what this does NOT do: any
    Authorization header that is present but unusable is still a 401. Falling
    back there would silently downgrade an expired session into a shared
    account, so a logged-in user whose token aged out would start writing
    interactions as someone else.

    The raw header has to be checked directly, because HTTPBearer(auto_error=
    False) hands back None for a *malformed* header ("Basic ...", a bare token
    with no scheme, an empty "Bearer ") exactly as it does for a missing one.
    Keying the fallback on `credentials is None` alone would let all of those
    through as the demo user.
    """
    if credentials is not None:
        return get_current_user(credentials)
    if request.headers.get("Authorization") is not None:
        raise unauthorized()
    if not ALLOW_ANONYMOUS:
        raise unauthorized()
    with db.connect() as conn:
        user = db.get_user_by_email(conn, DEMO_USER_EMAIL)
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
        "location_address": row["location_address"],
        "image_url": row["image_url"],
        "source_id": row["source_id"],
        # The page the event came from, for the panel's "Event page" link.
        "source_url": row["source_url"],
        "rsvp_url": row["rsvp_url"],
        "tags": list(row["tags"] or []),
        # Filled in by the queries in db.py that join this user's RSVP and interactions.
        "rsvp_status": row.get("rsvp_status", "none"),
        "liked": bool(row.get("liked", False)),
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
def get_feed(limit: int = 20, cursor: str | None = None, user: dict = Depends(get_current_user_or_demo)):
    # limit and cursor are accepted but ignored; every upcoming event comes back.
    # Soonest first until ranking by source weights arrives.
    with db.connect() as conn:
        rows = db.feed_rows(conn, user["id"])
    return {"events": [to_event_card(r) for r in rows], "next_cursor": None}


@app.post("/events/{event_id}/interaction", status_code=204)
def record_interaction(event_id: int, body: Interaction, user: dict = Depends(get_current_user_or_demo)):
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


@app.post("/events/{event_id}/rsvp", status_code=204)
def create_rsvp(event_id: int, body: RsvpRequest | None = None, user: dict = Depends(get_current_user)):
    status = body.status if body else "going"
    with db.connect() as conn:
        if not db.event_exists(conn, event_id):
            raise HTTPException(status_code=404, detail="No event with this id")
        db.set_rsvp(conn, user["id"], event_id, status)
    return Response(status_code=204)


@app.delete("/events/{event_id}/rsvp", status_code=204)
def cancel_rsvp(event_id: int, user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        if not db.event_exists(conn, event_id):
            raise HTTPException(status_code=404, detail="No event with this id")
        db.delete_rsvp(conn, user["id"], event_id)
    return Response(status_code=204)


@app.get("/me/rsvps")
def list_my_rsvps(user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        rows = db.my_rsvp_rows(conn, user["id"])
    return [to_event_card(r) for r in rows]
