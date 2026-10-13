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
- Every LLM call goes through an OpenAI-compatible API (`POST /v1/chat/completions`, `POST /v1/embeddings`) at `LLM_BASE_URL`. The variable includes the `/v1` suffix, like the OpenAI SDK's `base_url`. The switch between providers must be a URL change, never a code change.
- Cloud is **GCP** (Compute Engine, GKE), on AC215 course credits. Not AWS, not Bedrock.
- `llm-service` is a **gateway**: OpenAI-compatible downstream, Gemini's native API upstream. Chat is `gemini-3.5-flash-lite`; embeddings are `gemini-embedding-2` at **768 dimensions, fixed**. The Gemini key lives in the gateway only; nothing else in the repo holds it. See `docs/decisions/0001-llm-serving.md`.
- Embedding vectors are 768-dimensional and the model does not change. pgvector cannot index above ~2000 dimensions, and changing embedding models invalidates every stored vector even if the dimension matches.
- Retries belong to the gateway, not its callers. A 502 from `llm-service` means the call was already retried; treat it as permanent and move on.
- Later: self-host the **chat model only** on a GCE GPU instance via vLLM. Embeddings stay on Gemini.
- Every service has a Dockerfile and runs via `docker-compose.yml`. Kubernetes manifests go in `k8s/` later, one per service.
- Schema changes are Alembic migrations in `backend/alembic/versions/`, one per change, applied by `alembic upgrade head` when the backend container starts.
- Teammates work in parallel against `contracts/`. Changing a contract is a team decision, made in the same PR as the consumers' updates.

## Folder layout

```
contracts/      event.schema.json, openapi.yaml, fixtures/, validate_fixtures.py  (shared agreements)
backend/        FastAPI app: app/main.py (routes), app/db.py (SQL), app/security.py (passwords, JWTs), alembic/ (migrations), tests/
extractor/      main.py: targets -> events -> POST ingest
frontend/       Vite + React app (see frontend/README.md); BACKEND_NEEDS.md lists what it needs from the backend
llm-service/    main.py: OpenAI-compatible stub on :8001
crawler/        README only (discovers event URLs, emits targets.json format)
k8s/            README only (manifests later)
assets/logo/    brand assets, use in README and frontend
docs/decisions/ numbered decision records for choices the whole team depends on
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
- Frontend: `cd frontend && npm test` (Vitest: formatters and the mock backend's behavior).
- End to end: `docker compose up --build`, then check the three things listed under "How to run". The frontend builds with its mock on by default; with `VITE_USE_MOCK=false docker compose up --build`, a Like in the UI should add a row: `docker compose exec postgres psql -U yardbird -c "select * from interactions"`.
- Backend: `cd backend && pip install -r requirements-dev.txt && pytest` against a running Postgres (`docker compose up -d postgres`, then `alembic upgrade head`). Tests create their own users and events.

## Conventions

- Timestamps are ISO 8601 with an explicit offset. Postgres columns are `TIMESTAMPTZ`.
- `(source_id, external_id)` identifies an event; ingest upserts on it.
- `EventCard` (what the API returns) is a flattened view of an event plus per-user fields. It is deliberately not the same shape as `event.schema.json`.
- Backend paths follow `contracts/openapi.yaml` exactly, including the odd mix of `/feed` and `/api/v1/events/ingest`. Do not "tidy" paths without changing the spec.
- Config comes from environment variables. Each service has a `.env.example`; real `.env` files are gitignored. docker-compose sets variables explicitly and does not read `.env` files.
- Every stub entry file starts with a comment saying what it stubs, what it does, and what the real version should do. Keep that comment accurate when you replace the stub, then delete it when the stub is gone.
- Docker build context for backend, extractor, and frontend is the repo root so images can include `contracts/` (the frontend's mock imports the fixtures). Other services build from their own folder.
- Python 3.12, no framework beyond FastAPI + psycopg. JavaScript (not TypeScript) in the frontend until the team decides otherwise.

## What is a stub vs real

| Piece | Status | Stub behaviour | Real version should |
|---|---|---|---|
| `contracts/*` | **Real** | The schema, spec, and fixtures are the actual agreements | Evolve by team decision only |
| `docker-compose.yml`, Dockerfiles | **Real** (dev-grade) | Dev servers, no secrets management | Production images and `k8s/` manifests |
| CI `contracts.yml` | **Real** | Validates fixtures, lints spec | Add service tests as they appear |
| `backend` ingest + schema | Real logic, stub-grade | Validates against the schema, upserts. Alembic migrations run on container start | Service credential on ingest |
| `backend` auth | **Real** | Register, login, JWT bearer tokens (Argon2 hashes, 24h expiry). Temporary `ALLOW_ANONYMOUS` shim serves token-less feed and interaction requests as the demo user unless set to false | Delete the shim |
| `backend` `/feed` | Real logic, stub-grade | Upcoming events the user has not disliked, soonest first, with real `rsvp_status`. Ignores `limit`/`cursor` | Cursor paging, per-user ranking |
| `backend` `/events/{id}/interaction` | **Real** | Records for the token's user, 404 on unknown id | |
| `backend` RSVPs | **Real** | `POST`/`DELETE /events/{id}/rsvp` with `going` or `interested`, `GET /me/rsvps`. Always need a token | |
| `backend` `/ask` | Missing | Not implemented | Per `openapi.yaml` |
| `extractor` | Stub | Prints target URLs, posts the fixture file | Fetch pages, call the LLM, validate, post |
| `llm-service` | Stub | Canned string, fixed 768-dim vector | Gateway to Gemini: enforces JSON against the caller's schema, pins 768 dimensions, owns retries, holds the key. Stub mode stays, so compose works without credentials. Later, chat moves to self-hosted vLLM |
| `frontend` | **Real**, on a mock backend | Every screen works against `src/mock.js` (fixture events, per-user saves in localStorage). Compose builds it in mock mode by default | Build with `VITE_USE_MOCK=false` once the backend implements `frontend/BACKEND_NEEDS.md`; later paging and `/ask` |
| `crawler`, `k8s` | Placeholder | README only | See each README |
