# Yardbird (repo: opentowork)

AC215 class project. A web app that scrapes event listings from websites, uses an LLM to turn raw pages into structured event records, stores them in Postgres, and shows each user a personalized feed they can like / dislike / skip and RSVP to.

## Product scope

1. **Scrape** event listings (social, career, academic). MVP: three preselected sites in `contracts/fixtures/targets.json`. Later: a crawler that discovers more.
2. **Extract** with an LLM: raw HTML (later images and emails) becomes records matching `contracts/event.schema.json`.
3. **Store** events and users in Postgres (pgvector extension later).
4. **Feed**: users log in, scroll events, mark each like / dislike / skip. A recommender uses those signals. MVP: weight events by which sources the user likes. Later: embedding similarity.
5. **RSVP**: users RSVP and see a list of their upcoming RSVPs.

Post-MVP: RAG (embed events on ingest, `POST /ask` retrieves by similarity and the LLM answers from them), Google Calendar integration, WhatsApp reminders and a WhatsApp chatbot.

## Decisions already made

- Backend: Python + FastAPI. Extractor and crawler: Python. Frontend: React (Vite). Database: Postgres.
- Every LLM call goes through an OpenAI-compatible API (`POST /v1/chat/completions`, `POST /v1/embeddings`) at `LLM_BASE_URL`. The variable includes the `/v1` suffix, like the OpenAI SDK's `base_url`. Start with a hosted API; later a self-hosted model on AWS EC2/EKS (not Bedrock). The switch must be a URL change, never a code change.
- Every service has a Dockerfile and runs via `docker-compose.yml`. Kubernetes manifests go in `k8s/` later, one per service.
- No migration tooling yet. Tables are created with plain SQL on backend startup.
- Teammates work in parallel against `contracts/`. Changing a contract is a team decision, made in the same PR as the consumers' updates.

## Folder layout

```
contracts/      event.schema.json, openapi.yaml, fixtures/, validate_fixtures.py  (shared agreements)
backend/        FastAPI app: app/main.py (routes), app/db.py (SQL)
extractor/      main.py: targets -> events -> POST ingest
frontend/       Vite + React, src/App.jsx is the whole UI
llm-service/    main.py: OpenAI-compatible stub on :8001
crawler/        README only (discovers event URLs, emits targets.json format)
k8s/            README only (manifests later)
assets/logo/    brand assets, use in README and frontend
.github/workflows/contracts.yml   validates fixtures + lints openapi.yaml
docker-compose.yml  postgres + backend + llm-service + extractor (one-shot) + frontend
```

## How to run

```bash
docker compose up --build          # everything; frontend at http://localhost:5173
docker compose logs extractor      # should end with "ingest response: 200 {"inserted":25,"updated":0}"
curl http://localhost:8000/feed    # 25 EventCards, newest start_time first
docker compose down -v             # stop and wipe the database
```

Ports: backend 8000, llm-service 8001, frontend 5173, postgres 5432 (user/password/db all `yardbird`).

One service outside Docker (for fast iteration), with the rest in compose:

```bash
cd backend && cp .env.example .env && pip install -r requirements.txt && uvicorn app.main:app --reload
cd frontend && cp .env.example .env && npm install && npm run dev
cd extractor && cp .env.example .env && pip install -r requirements.txt && python main.py
```

## How to test

- Contracts: `python contracts/validate_fixtures.py` and `npx --yes @redocly/cli@latest lint contracts/openapi.yaml` (both run in CI on every push).
- End to end: `docker compose up --build`, then check the three things listed under "How to run". A Like in the UI should add a row: `docker compose exec postgres psql -U yardbird -c "select * from interactions"`.
- There are no unit tests yet. Add `backend/tests/` (pytest + httpx) and `frontend` tests when replacing a stub.

## Conventions

- Timestamps are ISO 8601 with an explicit offset. Postgres columns are `TIMESTAMPTZ`.
- `(source_id, external_id)` identifies an event; ingest upserts on it.
- `EventCard` (what the API returns) is a flattened view of an event plus per-user fields. It is deliberately not the same shape as `event.schema.json`.
- Backend paths follow `contracts/openapi.yaml` exactly, including the odd mix of `/feed` and `/api/v1/events/ingest`. Do not "tidy" paths without changing the spec.
- Config comes from environment variables. Each service has a `.env.example`; real `.env` files are gitignored. docker-compose sets variables explicitly and does not read `.env` files.
- Every stub entry file starts with a comment saying what it stubs, what it does, and what the real version should do. Keep that comment accurate when you replace the stub, then delete it when the stub is gone.
- Docker build context for backend and extractor is the repo root so images can include `contracts/`. Other services build from their own folder.
- Python 3.12, no framework beyond FastAPI + psycopg. JavaScript (not TypeScript) in the frontend until the team decides otherwise.

## What is a stub vs real

| Piece | Status | Stub behaviour | Real version should |
|---|---|---|---|
| `contracts/*` | **Real** | The schema, spec, and fixtures are the actual agreements | Evolve by team decision only |
| `docker-compose.yml`, Dockerfiles | **Real** (dev-grade) | Dev servers, no secrets management | Production images and `k8s/` manifests |
| CI `contracts.yml` | **Real** | Validates fixtures, lints spec | Add service tests as they appear |
| `backend` ingest + table creation | Real logic, stub-grade | Validates against the schema, upserts, creates tables on startup | Migrations, service credential on ingest |
| `backend` `/feed` | Stub | Every event, newest first, ignores `limit`/`cursor`, `rsvp_status` always `none` | Cursor paging, per-user ranking, real `rsvp_status` |
| `backend` `/events/{id}/interaction` | Stub | Inserts for user 1, 500 on unknown id | Current user from JWT, 404 on unknown id |
| `backend` auth, RSVP, `/ask` | Missing | Not implemented | Per `openapi.yaml` |
| `extractor` | Stub | Prints target URLs, posts the fixture file | Fetch pages, call the LLM, validate, post |
| `llm-service` | Stub | Canned string, fixed 768-dim vector | Real model behind the same routes, or point `LLM_BASE_URL` at a hosted API |
| `frontend` | Stub | One page, feed + Like button | Login, like/dislike/skip, RSVP list, paging |
| `crawler`, `k8s` | Placeholder | README only | See each README |
