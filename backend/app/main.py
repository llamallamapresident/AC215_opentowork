"""Yardbird backend (FastAPI): the API in contracts/openapi.yaml.

Routes:
    GET  /health                    readiness: 200 with the database up, 503 without
    POST /auth/register             create an account, return a JWT
    POST /auth/login                exchange credentials for a JWT
    GET  /me                        who the token belongs to: role, onboarded, and incoming_requests
                                    (friend requests waiting on them, the Social tab's badge)
    PATCH /me                       change the caller's username
    POST /api/v1/events/ingest      validate against contracts/event.schema.json, upsert
    GET  /feed                      upcoming, visible events the caller has not (last) disliked,
                                    ranked (sort=recommended: each card with its score and match
                                    tier) or a page at a time soonest first; every page says
                                    whether the caller is personalized
    GET  /me/taste                  the caller's taste profile: the written profile the assistant
                                    reads, the strongest likes and passes, the crowd's favourites,
                                    the stated picks and activity (app/persona.py)
    GET  /me/recap                  the caller's month (or year) on Yardbird: the events they went to,
                                    where, when, with whom, their bird, badges and next month's picks
                                    (app/recap.py)
    POST /events/{id}/interaction   record like/dislike/skip for the caller
    POST /signals                   implicit signals (impressions, dwell, opens, clicks, passes)
    POST /events/{id}/rsvp          save to the caller's list as going or interested
    DELETE /events/{id}/rsvp        remove from the caller's list
    GET  /me/rsvps                  the caller's list, upcoming only, soonest first
    GET  /me/profile                the stated preferences (contracts/profile.schema.json v2: picks
                                    and their less_ twins)
    PUT  /me/profile                replace them; the first save marks the account onboarded (GET /me)
    GET  /me/plans                  the caller's upcoming saved (going/interested) and hearted events
    GET  /users/search              accounts by username prefix, with how the caller stands with each
    GET  /friends                   accepted friends
    GET  /friends/requests          pending requests, incoming and outgoing
    GET  /friends/plans             upcoming events an accepted friend is going to, minus those the
                                    caller turned down
    POST /friends/{username}        ask to be friends, or accept their request
    DELETE /friends/{username}      unfriend, decline or cancel
    GET  /tags                      the taxonomy (contracts/taxonomy.json) with per-tag counts
    POST /ask                       the assistant (app/assistant.py): a planner call, code-run filters,
                                    the taste and question channels, a composer call that picks by
                                    handle; status no_model without a model, never 502/503; 429 past
                                    20 questions in 10 minutes
    GET  /me/picks                  today's daily picks as stored, re-checked; never calls the model
    POST /me/picks                  make (or return) today's picks: one composer call, or the Pecking
                                    Order top as mode fallback; 429 past 3 refreshes a day
    POST /me/picks/seen             the daily pop-up was shown today (204, idempotent)
    GET  /me/notifications          the daily email and WhatsApp settings, and whether WhatsApp is linked
    PUT  /me/notifications          turn the daily email or the WhatsApp reminders on or off
    POST /me/whatsapp/link          a code to send from the phone being linked (app/whatsapp.py)
    DELETE /me/whatsapp             unlink the phone
    GET  /whatsapp/webhook          Meta's verification handshake (app/whatsapp.py)
    POST /whatsapp/webhook          messages from WhatsApp, signed by Meta: the chatbot and its buttons
    GET  /email/action              the daily email's buttons: a page asking to confirm (app/emails.py)
    POST /email/action              ... and the decision, written as the website writes it
    GET  /email/unsubscribe         the email's unsubscribe link: a page asking to confirm
    POST /email/unsubscribe         ... and the unsubscribe itself (also the mail client's one-click POST)
    GET  /email/art/{name}          the email's pictures (category posters, the wordmark)
    GET  /admin/events              every stored event, searchable, with moderation state and counts
    POST /admin/events              add an event by hand (source_id "manual")
    GET  /admin/events/{id}         one event as the admin sees it
    PATCH /admin/events/{id}        hide or unhide, mark as a duplicate of another event
    PUT  /admin/events/{id}/overrides     replace the admin's field edits for an event
    DELETE /admin/events/{id}/overrides   back to the scraped values
    PUT  /admin/events/{id}/tags    the topic tags an event should carry, stored as overrides
    DELETE /admin/events/{id}/tags  back to the automatic tags
    POST /admin/events/{id}/retag   run the classifier for one event now
    GET  /admin/keywords            the classifier's keyword vocabulary, most used first
    PATCH /admin/keywords/{slug}    ban or unban a keyword
    POST /admin/keywords/{slug}/merge   fold a keyword into another
    GET  /admin/sources             per-source counts and the newest extracted_at
    GET  /admin/users               every account
    PATCH /admin/users/{id}         change an account's role
Auth is real: every route above except /health, /auth/*, /whatsapp/* (signed by Meta) and
/email/* (a signed token in the link, app/notify.py) acts as whoever the bearer token
identifies. /admin/* additionally needs role "admin" and answers
403 otherwise. Ingest is public because the spec marks it `security: []`.
Still to do: paging over the ranked order (a score has no stable cursor, see
recommender/PLAN.md v3), and a service credential on ingest.
"""
import hashlib
import json
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import httpx
import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

load_dotenv()

from . import actions, assistant, db, emails, enrich, keywords, notify, persona, ranking, recap, security, signals, tagging, taxonomy, tunnel, whatsapp  # noqa: E402  (they read env vars; .env first)
from . import cursor as cursor_codec  # noqa: E402
from . import requestlog  # noqa: E402

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))
EVENT_SCHEMA = json.loads((CONTRACTS_DIR / "event.schema.json").read_text(encoding="utf-8"))
# Logged at startup with the migration revision and the taxonomy version, so a
# log says which data versions this process ran with (docs/data-versioning.md).
EVENT_SCHEMA_SHA256 = hashlib.sha256((CONTRACTS_DIR / "event.schema.json").read_bytes()).hexdigest()
event_validator = Draft202012Validator(EVENT_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
# The profile (the user's stated preferences: the questionnaire's answers, editable on
# /profile) is validated the same way, so the form and the backend can never disagree
# about its shape.
PROFILE_SCHEMA = json.loads((CONTRACTS_DIR / "profile.schema.json").read_text(encoding="utf-8"))
profile_validator = Draft202012Validator(PROFILE_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
# The pick lists and the kind of taxonomy slug each must hold; a less_ list holds the same
# kind as its twin. Sources and less_sources are not checked: targets come and go, and the
# ranking ignores a source it never sees.
PROFILE_TOPIC_FIELDS = {
    "categories": "category", "subcategories": "subcategory", "tags": "general",
    "less_categories": "category", "less_subcategories": "subcategory", "less_tags": "general",
}
# Each "more of" list and its less_ twin. A value in both says two opposite things, so it
# is refused rather than guessed at.
PROFILE_TWINS = {field: f"less_{field}" for field in ("categories", "subcategories", "tags", "sources")}
# Profile v1's free-text fields. v2 has none (the assistant reads the written profile,
# app/persona.py), and migration 0021 took them out of stored profiles. For one release
# PUT drops them before validating, so a browser still running the old form can save;
# after that they are unknown fields like any other.
PROFILE_RETIRED_FIELDS = ("about", "interests", "looking_for", "avoid", "availability")
# Version and group labels come from the file; the tags themselves are read
# from the table, which startup keeps in step with the file.
TAXONOMY = taxonomy.load()

FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")

# Comma-separated addresses that are admins. Checked on register and login, so
# the first admin of a fresh database needs no SQL; after that, admins can
# promote others through PATCH /admin/users/{id}.
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}

# Events an admin types in by hand carry this source_id. The extractor never
# posts under it, so nothing it does can overwrite them.
MANUAL_SOURCE_ID = "manual"

# Responses smaller than this go out as they are: gzip's header and the CPU are not worth
# it for a 204 or a short JSON object.
GZIP_MINIMUM_BYTES = 1000

logger = logging.getLogger("yardbird.backend")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Mirror contracts/taxonomy.json into the tags table, so editing the file
    # and restarting is enough. Migration 0006 seeds a fresh database the same
    # way; this catches later edits. A failure here is logged, not fatal: the
    # table still holds the last good copy and /health reports the database.
    try:
        with db.connect() as conn:
            logger.info("taxonomy synced: %s", taxonomy.sync(conn, TAXONOMY))
            revision = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        logger.info("data versions: git_commit=%s schema_revision=%s taxonomy_version=%s event_schema_sha256=%s",
                    os.environ.get("GIT_COMMIT") or "unknown", revision["version_num"] if revision else None,
                    TAXONOMY.get("version"), EVENT_SCHEMA_SHA256[:12])
    except Exception:
        logger.exception("could not sync the taxonomy at startup; the tags table keeps its last contents")
    # Behind a quick tunnel, follow its address: the links on GKE and Meta's webhook (app/tunnel.py).
    stop_watch = tunnel.start_watch()
    yield
    if stop_watch:
        stop_watch.set()


requestlog.configure()
app = FastAPI(title="Yardbird backend", version="0.2.0", lifespan=lifespan)
# Compress any response over a kilobyte for a client that accepts gzip (every browser
# does). The ranked feed is ~700 KB of JSON and the deck refetches it after each burst of
# decisions; gzip makes it about 5x smaller (704 KB -> 146 KB on the dev feed, 2026-11-18)
# for ~12 ms of CPU. Added first, so it sits innermost, next to the routes: the request
# log's middleware passes a response on as a stream, whose size gzip cannot see, and
# outside it every response would be compressed, however small.
app.add_middleware(GZipMiddleware, minimum_size=GZIP_MINIMUM_BYTES)
requestlog.install(app)  # one JSON line per request (app/requestlog.py)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(whatsapp.router)  # /whatsapp/webhook: the chatbot (app/whatsapp.py)


class Interaction(BaseModel):
    action: Literal["like", "dislike", "skip"]


class RsvpRequest(BaseModel):
    # Must go is "going", Might go is "interested". No body at all means "going".
    status: Literal["going", "interested"] = "going"


class Signal(BaseModel):
    event_id: int
    kind: Literal["impression", "dwell", "detail", "link", "pass"]
    ms: int | None = Field(default=None, ge=0)
    surface: Literal["deck", "catalog", "multiday", "panel", "list"]
    position: int | None = Field(default=None, ge=0)


class SignalBatch(BaseModel):
    signals: list[Signal] = Field(min_length=1, max_length=200)


class Credentials(BaseModel):
    """Logging in. Registration adds a username (Registration below)."""
    email: EmailStr
    # The spec sets the floor at 8. Pydantic turns a shorter one into a 422
    # with the field name, which is the shape contracts/openapi.yaml promises.
    password: str = Field(min_length=8)


# Letters, digits and underscore, 3 to 20. Deliberately narrow: a username is
# shown to other people and typed to find them, so no spaces, no punctuation
# that reads differently in different fonts, and nothing that needs escaping in
# a URL. Migration 0018 puts the same rule on the column as a CHECK.
USERNAME_PATTERN = r"^[a-z0-9_]{3,20}$"

# Names the product needs for itself, or that would let one account be mistaken
# for the app or for staff. Checked after lowercasing. `plans` is a path of its own
# under /friends/ (GET /friends/plans), so it can never be a handle there.
RESERVED_USERNAMES = frozenset({
    "admin", "administrator", "yardbird", "support", "help", "api", "root",
    "me", "you", "staff", "moderator", "mod", "official", "system", "team",
    "plans",
})


def normalize_username(value: str) -> str:
    """The stored form of a handle, or ValueError.

    Lowercased first, so Simon and simon are one account -- the same rule email
    follows. What is stored is what other people will see. Registration and the
    change route share this, so the rule cannot drift between them.
    """
    name = value.strip().lower()
    if not re.fullmatch(USERNAME_PATTERN, name):
        raise ValueError("must be 3 to 20 characters, using lowercase letters, digits or underscore")
    if name in RESERVED_USERNAMES:
        raise ValueError("that username is reserved")
    return name


class Registration(Credentials):
    """Creating an account: credentials plus the public handle.

    Separate from Credentials so that logging in does not ask for a username.
    """
    username: str

    _normalize = field_validator("username")(classmethod(lambda cls, v: normalize_username(v)))


class UsernameChange(BaseModel):
    """PATCH /me: the one account field a user can change for now."""
    username: str

    _normalize = field_validator("username")(classmethod(lambda cls, v: normalize_username(v)))


class Token(BaseModel):
    token: str


class RoleChange(BaseModel):
    role: Literal["user", "admin"]


class EventModeration(BaseModel):
    """PATCH /admin/events/{id}. Only the keys sent are changed; `duplicate_of: null` clears it."""
    model_config = ConfigDict(extra="forbid")
    hidden: bool | None = None
    duplicate_of: int | None = None


class EventOverrides(BaseModel):
    """PUT /admin/events/{id}/overrides. Every key sent becomes an override, null included;
    keys left out fall back to the scraped value. Validated as a whole event below."""
    model_config = ConfigDict(extra="forbid")
    title: str | None = None
    description: str | None = None
    category: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    location_name: str | None = None
    location_address: str | None = None
    location_lat: float | None = None
    location_lng: float | None = None
    image_url: str | None = None
    rsvp_url: str | None = None
    source_url: str | None = None


class KeywordMerge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    into: str = Field(min_length=1)


class KeywordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    banned: bool


class EventTagSet(BaseModel):
    """PUT /admin/events/{id}/tags: the topic tags the event should carry. The
    first category is the primary one. Stored as the difference from the
    automatic assignment, so re-running the rules or the classifier keeps it."""
    model_config = ConfigDict(extra="forbid")
    categories: list[str] = Field(min_length=1, max_length=2)
    subcategories: list[str] = Field(default_factory=list, max_length=3)
    general_tags: list[str] = Field(default_factory=list)


class AskTurn(BaseModel):
    """One earlier message of a chat, oldest first. The server trusts only its text and
    its event ids, which it reads back from the database (app/assistant.py)."""
    model_config = ConfigDict(extra="ignore")
    role: Literal["user", "assistant"]
    text: str = Field("", max_length=600)
    event_ids: list[int] = Field(default_factory=list, max_length=6)


class AskRequest(BaseModel):
    """POST /ask. `previous_plan` is the AskResult.plan of the turn being followed up and is
    validated leniently by the assistant, never with a 422; `replan` false (a chip edit)
    runs it as given instead of asking the planner again."""
    model_config = ConfigDict(extra="forbid")
    question: str
    history: list[AskTurn] = Field(default_factory=list, max_length=6)
    previous_plan: dict | None = None
    replan: bool = True

    @field_validator("question")
    @classmethod
    def _question_length(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= 500:
            raise ValueError("question must be 1 to 500 characters")
        return value

    @field_validator("previous_plan", mode="before")
    @classmethod
    def _any_plan(cls, value):
        return value if isinstance(value, dict) else None


class DailyPicksRequest(BaseModel):
    """POST /me/picks: how many picks (at most 3), and whether to remake today's set."""
    model_config = ConfigDict(extra="forbid")
    count: int = Field(assistant.PICKS_MAX, ge=1, le=assistant.PICKS_MAX)
    refresh: bool = False


class NotificationSettingsUpdate(BaseModel):
    """PUT /me/notifications: only the settings sent change."""
    model_config = ConfigDict(extra="forbid")
    email_digest: bool | None = None
    whatsapp_reminders: bool | None = None


class ManualEvent(BaseModel):
    """POST /admin/events. The flat shape of event.schema.json minus what the backend fills in."""
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1)
    start_time: str
    source_url: str
    end_time: str | None = None
    description: str | None = None
    category: Literal["career", "social", "academic", "other"] | None = None
    location_name: str | None = None
    location_address: str | None = None
    location_lat: float | None = None
    location_lng: float | None = None
    image_url: str | None = None
    rsvp_url: str | None = None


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


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """The caller, if they are an admin; otherwise 403.

    403 and not 401 on purpose: the frontend signs the user out on any 401,
    and a signed-in non-admin opening /admin should just be told no.
    """
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def tag_fields(row: dict) -> dict:
    """The tag part of a card, from the `tags_json` and `keywords_json` arrays
    db.CARD_TAGS_JOIN builds.

    `category` is the primary category (ranking.primary_category, which the
    feed's exploration pass spreads too): the admin's choice if they made one,
    else the rules' or classifier's, else the first category tag, else the
    extractor's hint for an event that has not been tagged at all. `categories`
    lists the primary first.
    """
    tags = row.get("tags_json") or []
    primary = ranking.primary_category(row)
    categories = [t["slug"] for t in tags if t["kind"] == "category"]
    ordered = ([primary] if primary in categories else []) + [s for s in categories if s != primary]
    return {
        "category": primary,
        "categories": ordered,
        "subcategories": [t["slug"] for t in tags if t["kind"] == "subcategory"],
        "general_tags": [t["slug"] for t in tags if t["kind"] == "general"],
        "keywords": list(row.get("keywords_json") or []),
    }


def to_event_card(row: dict) -> dict:
    """events_effective row (+ tags_json) -> EventCard from contracts/openapi.yaml."""
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "start_time": row["start_time"].isoformat(),
        "end_time": row["end_time"].isoformat() if row["end_time"] else None,
        "location_name": row["location_name"],
        "location_address": row["location_address"],
        # Coordinates of the place, when the extractor could find them (extractor/geocode.py),
        # for the frontend's maps. Null for online events and places it could not pin.
        "location_lat": row.get("location_lat"),
        "location_lng": row.get("location_lng"),
        "image_url": row["image_url"],
        "source_id": row["source_id"],
        # The page the event came from, for the panel's "Event page" link.
        "source_url": row["source_url"],
        "rsvp_url": row["rsvp_url"],
        "tags": list(row["tags"] or []),
        # Filled in by the queries in db.py that join this user's RSVP and interactions.
        # How many people are going, the event's own headcount. `going` only, and
        # it includes the caller when they are going.
        "going_count": int(row.get("going_count") or 0),
        # Which of the caller's accepted friends are going (a Going RSVP only: the one
        # thing friends see of each other). Every card query joins it for the caller;
        # empty when none are, or when a query has no caller.
        "friends_going": list(row.get("friends_going_json") or []),
        "rsvp_status": row.get("rsvp_status", "none"),
        "liked": bool(row.get("liked", False)),
        # Set by Pecking Order (app/ranking.py): why the card is where it is (CardReason,
        # strongest first) and the first one's kind; [] and None on sort=soonest.
        "reason": row.get("reason"),
        "reasons": list(row.get("reasons") or []),
        # The ranked feed's own number and tier (EventCard in contracts/openapi.yaml). Only
        # GET /feed?sort=recommended fills them in (_feed_card below): every other card is
        # null, even one built from rows ranking.score_rows scored, because a score means
        # "where this sits in your feed" and only the feed ranks the whole list.
        "score": None,
        "match": None,
        **tag_fields(row),
    }


def to_admin_event(row: dict) -> dict:
    """Admin row (db.ADMIN_EVENT_SELECT) -> AdminEvent from contracts/openapi.yaml."""
    overrides = row["admin_overrides"] or {}
    tag_overrides = row.get("tag_overrides_json") or []
    return {
        **tag_fields(row),
        "tag_overrides": {
            "add": [o["slug"] for o in tag_overrides if o["action"] == "add"],
            "remove": [o["slug"] for o in tag_overrides if o["action"] == "remove"],
        },
        "enriched_at": _iso(row.get("enriched_at")),
        "enriched_model": row.get("enriched_model"),
        "id": row["id"],
        "source_id": row["source_id"],
        "external_id": row["external_id"],
        "source_url": row["source_url"],
        "title": row["title"],
        "description": row["description"],
        "start_time": _iso(row["start_time"]),
        "end_time": _iso(row["end_time"]),
        "location_name": row["location_name"],
        "location_address": row["location_address"],
        "location_lat": row["location_lat"],
        "location_lng": row["location_lng"],
        "image_url": row["image_url"],
        "rsvp_url": row["rsvp_url"],
        "tags": list(row["tags"] or []),
        "extracted_at": _iso(row["extracted_at"]),
        "confidence": row["confidence"],
        "hidden": bool(row["hidden"]),
        "duplicate_of": row["duplicate_of"],
        "overrides": overrides,
        # The scraped value behind each override, so the UI can show what changed.
        "scraped": {field: _iso(row[f"scraped_{field}"]) for field in overrides},
        "admin_updated_at": _iso(row["admin_updated_at"]),
        "stats": {"likes": int(row["likes"]), "dislikes": int(row["dislikes"]), "rsvps": int(row["rsvps"])},
    }


def to_user(row: dict) -> dict:
    """users row (db.USER_COLUMNS) -> User from contracts/openapi.yaml."""
    return {"id": row["id"], "email": row["email"], "username": row["username"],
            "role": row["role"], "onboarded": bool(row.get("onboarded", False))}


def schema_record(flat: dict) -> dict:
    """Flat admin fields -> the nested shape of event.schema.json, for validation and insert.

    None values are left out: every optional field may be absent, but some
    (description) may not be null.
    """
    location = {k: flat.get(f"location_{k}") for k in ("name", "address", "lat", "lng")}
    record = {k: v for k, v in flat.items() if not k.startswith("location_")}
    if any(v is not None for v in location.values()):
        record["location"] = location
    return {k: v for k, v in record.items() if v is not None}


def validate_or_422(record: dict) -> None:
    errors = [
        {"path": list(err.absolute_path), "message": err.message}
        for err in event_validator.iter_errors(record)
    ]
    if errors:
        raise HTTPException(status_code=422, detail=errors)


def _role_for(email: str) -> str:
    return "admin" if email in ADMIN_EMAILS else "user"


@app.get("/health")
def health():
    """Readiness, not just liveness.

    The process being up is not useful on its own: every route here needs the
    database, so a backend that cannot reach Postgres should report unhealthy
    and let docker-compose (and later Kubernetes) act on it. The spec defines
    the 503 for exactly this.
    """
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1")
    except Exception:
        # The real error goes to the log, never to the client: connection
        # strings carry credentials.
        logger.exception("health check could not reach the database")
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"status": "ok"}


@app.post("/auth/register", response_model=Token, status_code=201)
def register(body: Registration):
    email = body.email.lower()
    password_hash = security.hash_password(body.password)
    try:
        with db.connect() as conn:
            user = db.create_user(conn, email, body.username, password_hash, role=_role_for(email))
    except psycopg.errors.UniqueViolation as exc:
        # Relying on the UNIQUE constraints rather than a SELECT-then-INSERT:
        # two simultaneous registrations for the same email (or username)
        # cannot both win. The constraint name says which one lost.
        taken = "username" if (exc.diag.constraint_name or "").endswith("username_key") else "email"
        detail = ("That username is taken" if taken == "username"
                  else "An account with this email already exists")
        raise HTTPException(status_code=409, detail=detail)
    return Token(token=security.create_access_token(user["id"]))


@app.post("/auth/login", response_model=Token)
def login(body: Credentials):
    with db.connect() as conn:
        user = db.get_user_by_email(conn, body.email.lower())
        # One message for "no such account" and for "wrong password". Telling them
        # apart would let anyone test which email addresses are registered.
        if user is None or not security.verify_password(body.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        # An address added to ADMIN_EMAILS after the account existed becomes an admin here.
        if user["role"] != "admin" and _role_for(user["email"]) == "admin":
            db.set_user_role(conn, user["id"], "admin")
    return Token(token=security.create_access_token(user["id"]))


@app.get("/me")
def me(user: dict = Depends(get_current_user)):
    """The caller, plus `incoming_requests`: how many friend requests are waiting on
    them, for the Social tab's badge. The frontend reads /me when it starts and after
    Social actions, so the badge costs no extra call. Only this route counts them; the
    User from PATCH /me and the admin routes leaves the optional field out."""
    with db.connect() as conn:
        incoming = db.incoming_request_count(conn, user["id"])
    return {**to_user(user), "incoming_requests": incoming}


@app.patch("/me")
def change_username(body: UsernameChange, user: dict = Depends(get_current_user)):
    """Change the caller's handle.

    Setting it to the value it already has succeeds: the UPDATE touches one row,
    so the unique index sees no conflict. Anything else taken is a 409.

    The old handle is released immediately, so someone else can take it. That is
    fine while nothing links to a username; once mentions or profile links exist,
    a grace period would be worth adding so a freed handle cannot be used to pose
    as the account that just left it.
    """
    try:
        with db.connect() as conn:
            row = db.set_username(conn, user["id"], body.username)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="That username is taken")
    if row is None:
        raise unauthorized()  # the token named an account that no longer exists
    return to_user(row)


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
        known = db.tag_index(conn)
        for event in events:
            event_id, was_inserted = db.upsert_event_with_id(conn, event)
            if was_inserted:
                inserted += 1
            else:
                updated += 1
            # Rule tags from the hints just received. Cheap, and it keeps the
            # logistics tags right when a source changes its mind about an event.
            tagging.apply_rules(conn, event_id, known)
    return {"inserted": inserted, "updated": updated}


def _feed_card(row: dict) -> dict:
    """A ranked feed card: the card plus the ranked feed's own `score` and `match`."""
    return {**to_event_card(row), "score": row["score"], "match": row["match"]}


def _json(body: dict) -> Response:
    """The body as JSON, written by json.dumps directly. A ranked feed is ~300 cards with
    their reasons (~700 KB), and FastAPI's generic encoder took about 14 ms to walk it
    where json.dumps takes 2; every value in a card is already plain JSON."""
    return Response(content=json.dumps(body, ensure_ascii=False, separators=(",", ":")),
                    media_type="application/json")


@app.get("/feed")
def get_feed(
    sort: Literal["recommended", "soonest"] = "recommended",
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = None,
    category: list[str] = Query(default=[]),
    subcategory: list[str] = Query(default=[]),
    tag: list[str] = Query(default=[]),
    user: dict = Depends(get_current_user),
):
    """The feed. `recommended` is Pecking Order (app/ranking.py): the user's tastes order
    the rows, soonest first among equals, so a new user sees soonest first. It is the
    whole ranked list in one response with `next_cursor` null, because the ranking scores
    and varies the full candidate list and a score has no stable cursor (it moves as the
    user acts). Each card carries its `score` (what the order rests on, before the
    exploration pass) and its `match` tier, null for a user the ranking knows nothing
    about yet. `soonest` is the plain chronological order, the baseline, and it pages,
    with no reasons, scores or tiers. Both say whether the user is `personalized`.
    The tag filters are OR within a parameter and AND across them, and unknown slugs
    match nothing; a filtered ranked feed tiers its cards against the whole feed, so a
    card's tier never depends on the filter it was found through.

    Paging is by keyset rather than OFFSET. The cursor carries the sort key of the last
    row returned and the next query asks for rows strictly after it. With OFFSET, an
    event ingested (or disliked) between two requests shifts every later row, so the
    reader silently skips or repeats events.
    """
    after = None
    if cursor is not None:
        try:
            after = cursor_codec.decode(cursor)
        except ValueError:
            raise HTTPException(status_code=422, detail="Malformed cursor")

    filters = dict(categories=category, subcategories=subcategory, general_tags=tag)
    with db.connect() as conn:
        if sort == "recommended":
            rows = db.feed_rows(conn, user["id"], **filters)
            whole = db.feed_rows(conn, user["id"]) if any(filters.values()) else None
            rows, personalized = ranking.ranked_page(conn, user["id"], rows, tier_rows=whole)
            return _json({"events": [_feed_card(r) for r in rows], "next_cursor": None,
                          "personalized": personalized})
        rows = db.feed_rows(conn, user["id"], limit=limit, after=after, **filters)
        personalized = ranking.personalized(conn, user["id"])

    # db.feed_rows fetches limit+1. If it came back full there is another page,
    # and the extra row is not part of this one.
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = cursor_codec.encode(rows[-1]["start_time"], rows[-1]["id"]) if has_more else None
    return _json({"events": [to_event_card(r) for r in rows], "next_cursor": next_cursor,
                  "personalized": personalized})


@app.get("/me/taste")
def get_my_taste(user: dict = Depends(get_current_user)):
    """The caller's taste profile (TasteProfile, contracts/openapi.yaml): the written
    profile the assistant reads (app/persona.py), the strongest likes and passes behind
    the feed with where each comes from, what is popular on campus, the stated picks and
    how active the user has been. Never the titles of their saves."""
    with db.connect() as conn:
        return persona.taste_profile(conn, user["id"])


@app.get("/me/recap")
def get_my_recap(
    period: str | None = Query(default=None, max_length=7, description="YYYY-MM or YYYY; the last finished month by default"),
    user: dict = Depends(get_current_user),
):
    """The caller's recap (Recap, contracts/openapi.yaml): one month or one year of what they
    did on Yardbird, for the Recap page's story and report (app/recap.py). "Went" is a Going
    RSVP on an event that has started: Yardbird has no check-in. No model call. 422 for a
    period that is not YYYY-MM or YYYY, or has not started."""
    now = datetime.now(timezone.utc)
    try:
        chosen = recap.parse_period(period, now, joined=user.get("created_at"))
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from None
    with db.connect() as conn:
        out = recap.build(conn, user, chosen, now)
    out["next"]["picks"] = [to_event_card(r) for r in out["next"]["picks"]]
    return out


@app.post("/events/{event_id}/interaction", status_code=204)
def record_interaction(event_id: int, body: Interaction, user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        if not actions.interact(conn, user["id"], event_id, body.action):
            raise HTTPException(status_code=404, detail="No event with this id")
    return Response(status_code=204)


@app.post("/signals", status_code=204)
def record_signals(body: SignalBatch, user: dict = Depends(get_current_user)):
    # The raw log and the aggregates always land; moving the totals runs in a
    # savepoint like actions._totals_follow, so a ranking bug can never lose the signals.
    with db.connect() as conn:
        summary = signals.record_batch(conn, user["id"], [s.model_dump() for s in body.signals], apply=False)
        if summary["pair_ids"]:
            try:
                with conn.transaction():
                    signals.apply_pairs(conn, user["id"], summary["pair_ids"])
            except Exception:
                logger.exception("signal totals not updated for user %s; run python -m app.ranking --rebuild",
                                 user["id"])
    return Response(status_code=204)


@app.post("/events/{event_id}/rsvp", status_code=204)
def create_rsvp(event_id: int, body: RsvpRequest | None = None, user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        if not actions.rsvp(conn, user["id"], event_id, body.status if body else "going"):
            raise HTTPException(status_code=404, detail="No event with this id")
    return Response(status_code=204)


@app.delete("/events/{event_id}/rsvp", status_code=204)
def cancel_rsvp(event_id: int, user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        if not actions.cancel_rsvp(conn, user["id"], event_id):
            raise HTTPException(status_code=404, detail="No event with this id")
    return Response(status_code=204)


@app.get("/me/rsvps")
def list_my_rsvps(user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        rows = db.my_rsvp_rows(conn, user["id"])
    return [to_event_card(r) for r in rows]


@app.get("/me/profile")
def get_my_profile(user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        return db.get_profile(conn, user["id"])


def _profile_follow(conn, user_id: int, now: datetime) -> None:
    """The ranking hears about a profile save (app/ranking.py profile_changed), inside a
    savepoint like actions._totals_follow: the profile is stored whatever the ranking does."""
    try:
        with conn.transaction():
            ranking.profile_changed(conn, user_id, now)
    except Exception:
        logger.exception("ranking totals not updated for user %s after a profile save; "
                         "run python -m app.ranking --rebuild", user_id)


def _profile_conflicts(profile: dict) -> list[dict]:
    """One 422 entry per value that is both in a field and in its less_ twin. The path
    names its place in the less_ list, so a client that drops what a 422 names (the
    questionnaire's Skip retries that way) keeps the "more of" pick and loses only the
    "less of" one."""
    errors = []
    for field, twin in PROFILE_TWINS.items():
        more = set(profile.get(field, ()))
        errors += [{"path": [twin, i], "message": f"{value!r} is in both {field} and {twin}"}
                   for i, value in enumerate(profile.get(twin, ())) if value in more]
    return errors


@app.put("/me/profile")
def put_my_profile(body: dict, user: dict = Depends(get_current_user)):
    """Replace the whole profile and return what was stored. Retired v1 text fields are
    dropped first (PROFILE_RETIRED_FIELDS). Then the schema (shape, lengths, spelling),
    like ingest; then what a schema cannot know: each topic slug against the taxonomy, of
    the kind its field holds, and no value in a field and its less_ twin at once. 422
    lists every problem and stores nothing. The first successful save, even of {} (a
    skipped questionnaire), marks the account onboarded."""
    retired = [key for key in PROFILE_RETIRED_FIELDS if key in body]
    if retired:
        # How many, never what: the words people wrote about themselves stay out of logs.
        logger.info("profile save for user %s dropped %d retired text field(s)", user["id"], len(retired))
        body = {key: value for key, value in body.items() if key not in retired}
    errors = []
    for err in profile_validator.iter_errors(body):
        if err.validator == "additionalProperties" and not err.absolute_path:
            # jsonschema reports an unknown key at the root; name the key, so the
            # frontend's error text (errors.js) can say which field is wrong.
            errors += [{"path": [key], "message": "is not a profile field"}
                       for key in body if key not in PROFILE_SCHEMA["properties"]]
        else:
            errors.append({"path": list(err.absolute_path), "message": err.message})
    with db.connect() as conn:
        if not errors:
            known = db.tag_index(conn)
            for field, kind in PROFILE_TOPIC_FIELDS.items():
                for i, slug in enumerate(body.get(field, [])):
                    if known.get(slug, {}).get("kind") != kind:
                        errors.append({"path": [field, i], "message": f"{slug!r} is not a {kind} slug in the taxonomy"})
            errors += _profile_conflicts(body)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        now = datetime.now(timezone.utc)
        db.set_profile(conn, user["id"], body, now)
        _profile_follow(conn, user["id"], now)
    return body


@app.get("/me/plans")
def my_plans(user: dict = Depends(get_current_user)):
    """Social's "Mine": upcoming events the caller saved (Going or Maybe) or hearted,
    soonest first. A hidden event leaves; one an admin later marked as a duplicate stays,
    as on GET /me/rsvps, because the user chose that row (db.MY_PLANS_SQL)."""
    with db.connect() as conn:
        rows = db.my_plan_rows(conn, user["id"])
    return {"events": [to_event_card(r) for r in rows]}


# -- friends ------------------------------------------------------------------
#
# Mutual: one side asks, the other accepts (migration 0020). A friend object is
# only an id and a username -- never the email, which stays the login and is not
# something a friendship entitles anyone to.

def to_friend(row: dict) -> dict:
    return {"id": row["id"], "username": row["username"]}


# db.request_friendship's reasons for having nothing to do, as the words a 409 carries:
# the Social page shows `detail` as it is.
FRIEND_CONFLICTS = {"already friends": "You're already friends", "already asked": "You already asked them"}


def _user_by_username_or_404(conn, username: str) -> dict:
    user = db.get_user_by_username(conn, username.strip().lower())
    if user is None:
        raise HTTPException(status_code=404, detail="No account with this username")
    return user


@app.get("/users/search")
def search_users(q: str = Query(min_length=1, max_length=20), user: dict = Depends(get_current_user)):
    """Accounts whose username starts with `q`, with how the caller stands with each.

    Never the caller, and never an email: this is how you find someone to add,
    so it shows only what a stranger may see.
    """
    with db.connect() as conn:
        rows = db.search_users(conn, user["id"], q.strip().lower())
    return [{**to_friend(r), "friendship": r["friendship"], "direction": r["direction"]} for r in rows]


@app.get("/friends")
def list_friends(user: dict = Depends(get_current_user)):
    with db.connect() as conn:
        return [to_friend(r) for r in db.list_friends(conn, user["id"])]


@app.get("/friends/requests")
def list_friend_requests(user: dict = Depends(get_current_user)):
    """Pending requests both ways, so one call fills the whole requests screen."""
    with db.connect() as conn:
        rows = db.list_requests(conn, user["id"])
    return {
        "incoming": [to_friend(r) for r in rows if r["direction"] == "incoming"],
        "outgoing": [to_friend(r) for r in rows if r["direction"] == "outgoing"],
    }


# Registered above every /friends/{username} route on purpose: FastAPI matches in
# registration order, so a GET /friends/{username} added later cannot take "plans" for a
# username (RESERVED_USERNAMES keeps anyone from registering it, too).
@app.get("/friends/plans")
def friends_plans(user: dict = Depends(get_current_user)):
    """Social's "Friends'": upcoming, visible events at least one accepted friend is
    going to, soonest first, each with the caller's own RSVP and heart. Going only, the
    RSVP friends already see on cards: a friend's Maybe and hearts stay private. An event
    the caller last marked Not for me is left out, as the feed leaves it out."""
    with db.connect() as conn:
        rows = db.friend_plan_rows(conn, user["id"])
    return {"events": [to_event_card(r) for r in rows]}


@app.post("/friends/{username}", status_code=200)
def add_friend(username: str, user: dict = Depends(get_current_user)):
    """Ask to be friends, or accept if they already asked.

    One route for both because that is what the button means: pressing "Add"
    on someone who has already asked you is an acceptance, not a second request.
    The response says which happened, so the client does not have to guess.
    """
    with db.connect() as conn:
        other = _user_by_username_or_404(conn, username)
        if other["id"] == user["id"]:
            raise HTTPException(status_code=422, detail="You cannot add yourself")
        try:
            status = db.request_friendship(conn, user["id"], other["id"])
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=FRIEND_CONFLICTS.get(str(exc), str(exc)))
    return {"username": other["username"], "status": status}


@app.delete("/friends/{username}", status_code=204)
def remove_friend(username: str, user: dict = Depends(get_current_user)):
    """Unfriend, decline, or cancel a request -- the same row going away.

    204 whether or not there was anything there, so pressing it twice is not an
    error. Nothing records the refusal, so they can ask again.
    """
    with db.connect() as conn:
        other = _user_by_username_or_404(conn, username)
        db.remove_friendship(conn, user["id"], other["id"])
    return Response(status_code=204)


@app.get("/tags")
def get_tags(_: dict = Depends(get_current_user)):
    """The taxonomy as the filter bar needs it: nested, labelled, with a count
    of upcoming visible events per tag so empty tags can be hidden."""
    with db.connect() as conn:
        rows = db.list_tags(conn)
        counts = db.tag_counts(conn)

    def tag(r: dict) -> dict:
        return {"slug": r["slug"], "label": r["label"], "description": r["description"],
                "count": counts.get(r["slug"], 0)}

    categories = {}
    for r in rows:
        if r["kind"] == "category":
            categories[r["slug"]] = {**tag(r), "fallback": bool(r["fallback"]), "subcategories": []}
    for r in rows:
        if r["kind"] == "subcategory" and r["parent_slug"] in categories:
            categories[r["parent_slug"]]["subcategories"].append({**tag(r), "parent": r["parent_slug"]})
    return {
        "version": TAXONOMY["version"],
        "groups": TAXONOMY["groups"],
        "categories": list(categories.values()),
        "general": [{**tag(r), "group": r["tag_group"]} for r in rows if r["kind"] == "general"],
    }


@app.post("/ask")
def ask(body: AskRequest, user: dict = Depends(get_current_user)):
    """The assistant (app/assistant.py): plan, gather from the taste and question
    channels, compose, guard. Always an AskResult: with no model behind llm-service
    (stub, unreachable, slow, failing) the status is "no_model" and the picks come from
    the same channels without the model's words, never a 502 or 503. 429 past the
    per-user limit."""
    with db.connect() as conn, llm_client() as client:
        try:
            return assistant.ask(conn, client, user["id"], body)
        except assistant.RateLimited:
            raise HTTPException(status_code=429, detail="You're asking quickly. Try again in a minute.") from None


@app.get("/me/picks")
def get_daily_picks(user: dict = Depends(get_current_user)):
    """Today's daily picks as stored, re-checked against the caller's RSVPs and hearts,
    with whether the pop-up was seen. Never calls the model: status "none" says there is
    no set yet, and POST makes one."""
    with db.connect() as conn:
        return assistant.get_daily_picks(conn, user["id"])


@app.post("/me/picks")
def make_daily_picks(body: DailyPicksRequest | None = None, user: dict = Depends(get_current_user)):
    """Today's daily picks: the day's set, or a new one (one model call) when there is
    none or `refresh` asks for more. Without a model, Pecking Order's top as mode
    "fallback", not stored. 429 once today's set was remade three times."""
    body = body or DailyPicksRequest()
    with db.connect() as conn, llm_client() as client:
        try:
            return assistant.daily_picks(conn, client, user["id"], count=body.count, refresh=body.refresh)
        except assistant.RefreshLimit:
            raise HTTPException(status_code=429, detail="That's all the fresh picks for today. "
                                                        "Come back tomorrow for more.") from None


@app.post("/me/picks/seen", status_code=204)
def daily_picks_seen(user: dict = Depends(get_current_user)):
    """The pop-up was shown today. Idempotent; the first time is the one kept."""
    with db.connect() as conn:
        assistant.mark_seen(conn, user["id"])
    return Response(status_code=204)


# -- notifications: the daily email and WhatsApp (decision 0010) ------------------

def _mask_number(number: str | None) -> str | None:
    """'+16175551234' -> '•••• 1234': enough to recognise one's own phone, no more."""
    return f"•••• {number[-4:]}" if number else None


def to_notification_settings(row: dict) -> dict:
    """users row (db.NOTIFY_COLUMNS) -> NotificationSettings from contracts/openapi.yaml."""
    linked = bool(row["whatsapp_number"])
    return {
        "email": row["email"],
        "email_digest": bool(row["email_digest"]),
        "email_available": True,
        "whatsapp": {
            "available": whatsapp.link_available(),
            "linked": linked,
            "number": _mask_number(row["whatsapp_number"]),
            "reminders": bool(row["whatsapp_reminders"]) if linked else False,
            "linked_at": _iso(row["whatsapp_linked_at"]),
            # The number to message, for "Open chat" once linked; null without WhatsApp.
            "business_number": f"+{whatsapp.WHATSAPP_BUSINESS_NUMBER}" if whatsapp.link_available() else None,
        },
    }


@app.get("/me/notifications")
def get_notifications(user: dict = Depends(get_current_user)):
    """The daily email's setting (off until the user turns it on) and the WhatsApp link:
    whether this deployment offers it, whether a phone is linked (its last four digits),
    and the reminders' setting."""
    with db.connect() as conn:
        return to_notification_settings(db.notification_settings(conn, user["id"]))


@app.put("/me/notifications")
def put_notifications(body: NotificationSettingsUpdate, user: dict = Depends(get_current_user)):
    """Turn the daily email or the WhatsApp reminders on or off; what is not sent stays."""
    with db.connect() as conn:
        row = db.set_notification_settings(conn, user["id"], datetime.now(timezone.utc),
                                           email_digest=body.email_digest, whatsapp_reminders=body.whatsapp_reminders)
    return to_notification_settings(row)


@app.post("/me/whatsapp/link")
def make_whatsapp_link(user: dict = Depends(get_current_user)):
    """A code for linking a phone, good for ten minutes: the student sends "LINK <code>"
    from WhatsApp (`link` opens it typed in). 503 when this deployment has no WhatsApp."""
    if not whatsapp.link_available():
        raise HTTPException(status_code=503, detail="WhatsApp isn't set up on this Yardbird yet.")
    with db.connect() as conn:
        code, expires = whatsapp.new_link_code(conn, user["id"], datetime.now(timezone.utc))
    return {"code": code, "link": whatsapp.wa_link(code), "expires_at": expires.isoformat(),
            "business_number": f"+{whatsapp.WHATSAPP_BUSINESS_NUMBER}"}


@app.delete("/me/whatsapp", status_code=204)
def unlink_whatsapp(user: dict = Depends(get_current_user)):
    """Disconnect the phone: no more reminders or chat, and the conversation is deleted."""
    with db.connect() as conn:
        whatsapp.unlink(conn, user["id"])
    return Response(status_code=204)


# The pages the email's links open carry a signed token in their URL: never cached, never
# sent on as a Referer to whatever they link to, and never framed by another site (a framed
# confirm button could be clicked by a trick).
PAGE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex",
                "X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}


def _page(content: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(content, status_code=status, headers=PAGE_HEADERS)


EXPIRED_LINK = ("This link has expired", "Buttons in the daily email work for a week. Open Yardbird to find the event.")
GONE_EVENT = ("This event isn't listed any more", "It may be over, or its organizers took it down.")


def _email_action(t: str, *, confirm: bool):
    info = notify.read_link_token(t)
    if info is None or info["action"] == "unsubscribe":
        return _page(emails.problem_page(*EXPIRED_LINK), 400)
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        if db.get_user_by_id(conn, info["user_id"]) is None:
            return _page(emails.problem_page(*EXPIRED_LINK), 400)
        rows = db.cards_for(conn, info["user_id"], [info["event_id"]])
        if not rows:
            return _page(emails.problem_page(*GONE_EVENT), 410)
        row = rows[0]
        if not confirm:
            return _page(emails.action_confirm_page(info["action"], row, now))
        if info["action"] == "going":
            actions.rsvp(conn, info["user_id"], row["id"], "going")
        else:
            actions.interact(conn, info["user_id"], row["id"], info["action"])
    logger.info("email action user=%s action=%s event=%s", info["user_id"], info["action"], row["id"])
    return _page(emails.action_done_page(info["action"], row, now))


@app.get("/email/action", response_class=HTMLResponse)
def email_action_page(t: str = ""):
    """A button in the daily email: a page naming the event with one button to confirm.
    Only a page, because mail scanners open every link in an email; nothing is written
    until the button is pressed."""
    return _email_action(t, confirm=False)


@app.post("/email/action", response_class=HTMLResponse)
def email_action(t: str = ""):
    """The confirm button: the decision, written through app/actions.py like the website's."""
    return _email_action(t, confirm=True)


def _unsubscribe(t: str, *, confirm: bool):
    info = notify.read_link_token(t)
    if info is None or info["action"] != "unsubscribe":
        return _page(emails.problem_page("This link doesn't work", "Turn the daily email off in your profile instead."),
                     400)
    with db.connect() as conn:
        row = db.notification_settings(conn, info["user_id"])
        if row is None:
            return _page(emails.problem_page("This link doesn't work", "That account no longer exists."), 400)
        if not confirm:
            return _page(emails.unsubscribe_confirm_page(row["email"]))
        db.set_notification_settings(conn, info["user_id"], datetime.now(timezone.utc), email_digest=False)
    logger.info("email unsubscribe user=%s", info["user_id"])
    return _page(emails.unsubscribe_done_page())


@app.get("/email/unsubscribe", response_class=HTMLResponse)
def email_unsubscribe_page(t: str = ""):
    return _unsubscribe(t, confirm=False)


@app.post("/email/unsubscribe", response_class=HTMLResponse)
def email_unsubscribe(t: str = ""):
    """Also what a mail client's own Unsubscribe button POSTs (RFC 8058, List-Unsubscribe-Post):
    the body says List-Unsubscribe=One-Click, and the token in the URL is all that counts."""
    return _unsubscribe(t, confirm=True)


EMAIL_ASSETS = Path(__file__).resolve().parent / "email_assets"


@app.get("/email/art/{name}")
def email_art(name: str):
    """The email's pictures (the wordmark for the pages its links open; the email itself
    carries its pictures inline), cached by browsers for a day."""
    path = EMAIL_ASSETS / name
    if not re.fullmatch(r"[a-z0-9-]+\.(png|jpg)", name) or not path.is_file():
        raise HTTPException(status_code=404, detail="No such picture")
    media = "image/jpeg" if name.endswith(".jpg") else "image/png"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=86400"})


# -- admin --------------------------------------------------------------------

def _admin_event_or_404(conn, event_id: int) -> dict:
    row = db.admin_event(conn, event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No event with this id")
    return row


@app.get("/admin/events")
def admin_list_events(
    q: str | None = None,
    source_id: str | None = None,
    hidden: bool | None = None,
    max_confidence: float | None = Query(None, ge=0, le=1),
    include_past: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: dict = Depends(require_admin),
):
    with db.connect() as conn:
        rows, total = db.admin_events(conn, q=q, source_id=source_id, hidden=hidden,
                                      max_confidence=max_confidence, include_past=include_past,
                                      limit=limit, offset=offset)
    return {"events": [to_admin_event(r) for r in rows], "total": total}


@app.post("/admin/events", status_code=201)
def admin_create_event(body: ManualEvent, _: dict = Depends(require_admin)):
    record = schema_record(body.model_dump())
    record.update({
        "source_id": MANUAL_SOURCE_ID,
        "external_id": f"manual-{uuid.uuid4().hex[:12]}",
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tags": [],
        "confidence": 1.0,
    })
    # The same validator ingest uses, so a hand-typed event obeys the same contract.
    validate_or_422(record)
    with db.connect() as conn:
        event_id = db.insert_event_returning_id(conn, record)
        row = db.admin_event(conn, event_id)
    return to_admin_event(row)


@app.get("/admin/events/{event_id}")
def admin_get_event(event_id: int, _: dict = Depends(require_admin)):
    with db.connect() as conn:
        return to_admin_event(_admin_event_or_404(conn, event_id))


@app.patch("/admin/events/{event_id}")
def admin_moderate_event(event_id: int, body: EventModeration, _: dict = Depends(require_admin)):
    changes = body.model_dump(exclude_unset=True)
    with db.connect() as conn:
        _admin_event_or_404(conn, event_id)
        if "duplicate_of" in changes and changes["duplicate_of"] is not None:
            if changes["duplicate_of"] == event_id:
                raise HTTPException(status_code=422, detail="An event cannot be a duplicate of itself")
            if not db.event_exists(conn, changes["duplicate_of"]):
                raise HTTPException(status_code=422, detail="duplicate_of names an event that does not exist")
        if "hidden" in changes and changes["hidden"] is not None:
            db.set_event_hidden(conn, event_id, changes["hidden"])
        if "duplicate_of" in changes:
            db.set_event_duplicate_of(conn, event_id, changes["duplicate_of"])
        return to_admin_event(db.admin_event(conn, event_id))


@app.put("/admin/events/{event_id}/overrides")
def admin_set_overrides(event_id: int, body: EventOverrides, _: dict = Depends(require_admin)):
    overrides = body.model_dump(exclude_unset=True)
    with db.connect() as conn:
        row = _admin_event_or_404(conn, event_id)
        # Validate the event as it would read with these overrides applied, with
        # the same validator ingest uses: an edit cannot break the contract.
        merged = {field: _iso(row[f"scraped_{field}"]) for field in db.OVERRIDABLE_FIELDS}
        merged.update(overrides)
        record = schema_record(merged)
        record.update({
            "source_id": row["source_id"],
            "external_id": row["external_id"],
            "extracted_at": _iso(row["extracted_at"]),
        })
        validate_or_422(record)
        db.set_event_overrides(conn, event_id, overrides)
        # The rules read the effective fields (category, times), so re-run them.
        tagging.apply_rules(conn, event_id, db.tag_index(conn))
        return to_admin_event(db.admin_event(conn, event_id))


@app.delete("/admin/events/{event_id}/overrides")
def admin_clear_overrides(event_id: int, _: dict = Depends(require_admin)):
    with db.connect() as conn:
        _admin_event_or_404(conn, event_id)
        db.set_event_overrides(conn, event_id, {})
        tagging.apply_rules(conn, event_id, db.tag_index(conn))
        return to_admin_event(db.admin_event(conn, event_id))


@app.put("/admin/events/{event_id}/tags")
def admin_set_tags(event_id: int, body: EventTagSet, admin: dict = Depends(require_admin)):
    with db.connect() as conn:
        _admin_event_or_404(conn, event_id)
        known = db.tag_index(conn)

        # One {path, message} entry per problem, the shape the profile and ingest checks
        # use, so the admin page's error text can name the field (frontend errors.js).
        problems = []
        wanted = [("categories", i, "category", s) for i, s in enumerate(body.categories)] + \
                 [("subcategories", i, "subcategory", s) for i, s in enumerate(body.subcategories)] + \
                 [("general_tags", i, "general", s) for i, s in enumerate(body.general_tags)]
        seen = set()
        for field, i, kind, slug in wanted:
            if slug not in known:
                problems.append({"path": [field, i], "message": f"unknown tag {slug!r}"})
            elif known[slug]["kind"] != kind:
                problems.append({"path": [field, i], "message": f"{slug!r} is a {known[slug]['kind']}, not a {kind}"})
            elif kind == "subcategory" and known[slug]["parent_slug"] not in body.categories:
                problems.append({"path": [field, i],
                                 "message": f"subcategory {slug!r} belongs to {known[slug]['parent_slug']!r}, "
                                            "which is not one of the chosen categories"})
            if slug in seen:
                problems.append({"path": [field, i], "message": f"{slug!r} is listed twice"})
            seen.add(slug)
        if problems:
            raise HTTPException(status_code=422, detail=problems)
        slugs = [slug for *_, slug in wanted]

        # Store the difference from the automatic assignment, so a later re-run
        # of the rules or the classifier changes the base and the admin's
        # adds and removes still apply on top.
        automatic = db.automatic_tags(conn, event_id)
        desired = set(slugs)
        primary = body.categories[0]
        auto_primary = next((s for s, p in automatic.items() if p), None)
        adds = [(s, False) for s in slugs if s not in automatic and s != primary]
        if primary not in automatic or primary != auto_primary:
            adds.append((primary, True))
        removes = [s for s in automatic if s not in desired]
        db.set_tag_overrides(conn, event_id, adds, removes, admin["id"])
        return to_admin_event(db.admin_event(conn, event_id))


@app.delete("/admin/events/{event_id}/tags")
def admin_clear_tags(event_id: int, _: dict = Depends(require_admin)):
    with db.connect() as conn:
        _admin_event_or_404(conn, event_id)
        db.set_tag_overrides(conn, event_id, [], [], None)
        return to_admin_event(db.admin_event(conn, event_id))


def llm_client() -> httpx.Client:
    """The HTTP client for llm-service (the assistant, the daily picks, an admin's retag).
    A function so tests can swap in a fake gateway."""
    return httpx.Client()


@app.post("/admin/events/{event_id}/retag")
def admin_retag_event(event_id: int, _: dict = Depends(require_admin)):
    """Run the classifier for one event now, whatever its hash says. Synchronous:
    one model call, a few seconds. Admin tag overrides stay on top."""
    with db.connect() as conn:
        _admin_event_or_404(conn, event_id)
        with llm_client() as client:
            summary = enrich.run(conn, client, event_ids=[event_id], force=True, include_past=True)
        if summary["mode"] is None:
            raise HTTPException(status_code=503, detail="llm-service is unreachable; rule tags were refreshed")
        if summary["mode"] == "stub":
            raise HTTPException(status_code=503, detail="llm-service is in stub mode; set UPSTREAM_* on it "
                                                        "for the real model. Rule tags were refreshed")
        if summary["failed_batches"] or not summary["classified"]:
            raise HTTPException(status_code=502, detail="the model did not return a usable classification; "
                                                        "see the backend log")
        return to_admin_event(db.admin_event(conn, event_id))


def to_keyword(row: dict) -> dict:
    return {"slug": row["slug"], "label": row["label"], "usage_count": int(row["usage_count"]),
            "merged_into": row["merged_into"], "banned": bool(row["banned"]), "created_at": _iso(row["created_at"])}


@app.get("/admin/keywords")
def admin_list_keywords(q: str | None = None, include_retired: bool = False,
                        limit: int = Query(100, ge=1, le=500), _: dict = Depends(require_admin)):
    with db.connect() as conn:
        return [to_keyword(r) for r in keywords.list_keywords(conn, q=q, include_retired=include_retired, limit=limit)]


@app.patch("/admin/keywords/{slug}")
def admin_change_keyword(slug: str, body: KeywordChange, _: dict = Depends(require_admin)):
    with db.connect() as conn:
        if keywords.get(conn, slug) is None:
            raise HTTPException(status_code=404, detail="No keyword with this slug")
        keywords.set_banned(conn, slug, body.banned)
        return to_keyword(keywords.get(conn, slug))


@app.post("/admin/keywords/{slug}/merge")
def admin_merge_keyword(slug: str, body: KeywordMerge, _: dict = Depends(require_admin)):
    with db.connect() as conn:
        if slug == body.into:
            raise HTTPException(status_code=422, detail="A keyword cannot be merged into itself")
        if keywords.get(conn, slug) is None or keywords.get(conn, body.into) is None:
            raise HTTPException(status_code=404, detail="No keyword with this slug")
        keywords.merge(conn, slug, body.into)
        return to_keyword(keywords.get(conn, body.into))


@app.get("/admin/sources")
def admin_sources(_: dict = Depends(require_admin)):
    with db.connect() as conn:
        rows = db.source_stats(conn)
    return [
        {
            "source_id": r["source_id"],
            "events": int(r["events"]),
            "upcoming": int(r["upcoming"]),
            "hidden": int(r["hidden"]),
            "duplicates": int(r["duplicates"]),
            "edited": int(r["edited"]),
            "last_extracted_at": _iso(r["last_extracted_at"]),
            "avg_confidence": round(float(r["avg_confidence"]), 2) if r["avg_confidence"] is not None else None,
        }
        for r in rows
    ]


@app.get("/admin/users")
def admin_list_users(_: dict = Depends(require_admin)):
    with db.connect() as conn:
        return [to_user(r) for r in db.list_users(conn)]


@app.patch("/admin/users/{user_id}")
def admin_set_role(user_id: int, body: RoleChange, admin: dict = Depends(require_admin)):
    # The last admin demoting themselves would lock everyone out of /admin.
    if user_id == admin["id"] and body.role != "admin":
        raise HTTPException(status_code=409, detail="You cannot remove your own admin role")
    with db.connect() as conn:
        row = db.set_user_role(conn, user_id, body.role)
    if row is None:
        raise HTTPException(status_code=404, detail="No user with this id")
    return to_user(row)
