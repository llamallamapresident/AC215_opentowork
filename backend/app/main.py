"""STUB: Yardbird backend (FastAPI).

What it stubs: the backend API in contracts/openapi.yaml.
What it does: four endpoints, no auth, no error handling beyond schema
validation. Every request acts as user 1 (demo@example.com).
    GET  /health                    liveness, used by docker-compose
    POST /api/v1/events/ingest      validate against contracts/event.schema.json, upsert
    GET  /feed                      every event as an EventCard, newest start_time first
    POST /events/{id}/interaction   insert one interactions row for user 1, return 204
What the real version should do: JWT auth (POST /auth/register, /auth/login)
and a current-user dependency; cursor paging and per-user ranking on /feed
(MVP: weight by the sources the user likes); POST/DELETE /events/{id}/rsvp and
GET /me/rsvps; 404 for unknown ids; a service credential on ingest; and
POST /ask backed by pgvector plus the LLM at LLM_BASE_URL.
"""
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from jsonschema import Draft202012Validator
from pydantic import BaseModel

load_dotenv()

from . import db  # noqa: E402  (db reads DATABASE_URL, so .env must load first)

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))
EVENT_SCHEMA = json.loads((CONTRACTS_DIR / "event.schema.json").read_text(encoding="utf-8"))
event_validator = Draft202012Validator(EVENT_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)

DEMO_USER_ID = 1
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.create_tables_and_seed()
    yield


app = FastAPI(title="Yardbird backend (stub)", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class Interaction(BaseModel):
    action: Literal["like", "dislike", "skip"]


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
def get_feed(limit: int = 20, cursor: str | None = None):
    # limit and cursor are accepted but ignored; the whole table comes back.
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM events ORDER BY start_time DESC, id DESC").fetchall()
    return {"events": [to_event_card(r) for r in rows], "next_cursor": None}


@app.post("/events/{event_id}/interaction", status_code=204)
def record_interaction(event_id: int, body: Interaction):
    # Unknown event_id fails the foreign key and surfaces as a 500; the real version returns 404.
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO interactions (user_id, event_id, action) VALUES (%s, %s, %s)",
            (DEMO_USER_ID, event_id, body.action),
        )
    return Response(status_code=204)
