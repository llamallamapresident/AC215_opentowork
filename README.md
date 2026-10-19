<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/yardbird-mark-dark.svg">
    <img src="assets/logo/yardbird-mark.svg" alt="Yardbird logo: a crimson bird perched on a Y-shaped branch" width="150">
  </picture>
</p>

<h1 align="center">Yardbird</h1>

<p align="center"><strong>One feed for every campus event worth knowing about.</strong></p>

Yardbird scrapes event listings from websites, uses an LLM to turn the raw pages into clean event records, and shows each user a personalized feed they can like, dislike, skip, and RSVP to. AC215 course project; the repository keeps its original name, `opentowork`.

**Current state: walking skeleton.** Every layer exists and one set of fixture events flows end to end, but every service is a deliberately minimal stub that a teammate will replace. See [What each stub does](#what-each-stub-does).

---

## Quick start

You need Docker Desktop (or Docker Engine with the Compose plugin). Nothing else.

```bash
git clone https://github.com/llamallamapresident/opentowork.git
cd opentowork
docker compose up --build
```

Then open **http://localhost:5173**, create an account with any email and an 8+ character password, and you'll see the fixture events that have not happened yet. I'm Going and Maybe I'll Go save events to My list, and Not for me hides them; all of it is stored in Postgres under your account.

To see only the frontend, running on its built-in mock of the backend instead:

```bash
VITE_USE_MOCK=true docker compose up --build --no-deps frontend
```

What happened behind the scenes:

1. Postgres started and passed its healthcheck.
2. The backend applied its database migrations: tables for events, users, interactions, and RSVPs.
3. The extractor read `contracts/fixtures/targets.json` and pulled the upcoming events from SEAS, HBS, the Harvard Gazette calendar and Harvard Library. Those four sources publish structured data, so no model or API key is needed. It posted the events to the backend's ingest endpoint, printed a per-source table, and exited. The three LLM-read sources (Career Services, HKS, the i-lab) are skipped until llm-service has a Gemini key; see [`extractor/README.md`](extractor/README.md). With no internet access, `EXTRACTOR_ARGS=--fixtures docker compose up --build` posts the 25 fixture events instead.
4. The frontend was built into static files and served by nginx. Your browser loads it and calls the backend on port 8000 with the token you get when you sign in.

Useful checks:

```bash
docker compose logs extractor                 # per-source table: found / ok / rejected / new / updated
docker compose logs enricher                  # the classifier's summary; "mode": "stub" means rule tags only (no Gemini key)
curl -i http://localhost:8000/feed            # 401: the feed needs a token
curl -X POST http://localhost:8000/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"check@example.com","password":"password123"}'   # {"token": "..."}; use /auth/login on a rerun
curl -H "Authorization: Bearer <token>" http://localhost:8000/feed   # upcoming EventCards, soonest first
curl -H "Authorization: Bearer <token>" "http://localhost:8000/feed?category=arts&tag=free"   # filtered by the tags in contracts/taxonomy.json
curl -H "Authorization: Bearer <token>" http://localhost:8000/tags   # the taxonomy, with how many upcoming events carry each tag
curl -H "Authorization: Bearer <token>" http://localhost:8000/me     # {"id", "email", "role"}; ADMIN_EMAILS in .env makes an account an admin
curl -H "Authorization: Bearer <token>" http://localhost:8000/admin/sources   # per-source counts (admins only, 403 otherwise)
curl http://localhost:8000/docs               # FastAPI's interactive docs
docker compose exec postgres psql -U yardbird -c "select * from rsvps"          # what I'm Going and Maybe I'll Go saved
docker compose exec postgres psql -U yardbird -c "select * from interactions"   # likes and dislikes
docker compose down -v                        # stop everything and wipe the database
```

| Service | URL | Notes |
|---|---|---|
| frontend | http://localhost:5173 | Static build served by nginx |
| backend | http://localhost:8000 | FastAPI, docs at `/docs` |
| llm-service | http://localhost:8001 | OpenAI-compatible gateway (stub mode without a key); the extractor calls it for LLM sources |
| postgres | `localhost:5432` | user, password, and database are all `yardbird` |

## How it fits together

```
 contracts/fixtures/targets.json        contracts/fixtures/events.json
            │                                       │
            ▼                                       ▼
      ┌───────────┐   (real version: fetch page, ask LLM)   ┌─────────────┐
      │ extractor │ ──────────── POST /api/v1/events/ingest ─▶│   backend   │
      └───────────┘                                          │  (FastAPI)  │
                                                             └──────┬──────┘
      ┌─────────────┐  POST /v1/chat/completions                    │ SQL
      │ llm-service │◀─ POST /v1/embeddings  (not called yet)       ▼
      └─────────────┘                                        ┌─────────────┐
                                                             │  postgres   │
      ┌───────────┐   GET /feed                              │ events      │
      │ frontend  │ ─────────────────────────────────────────▶│ users       │
      │  (React)  │   POST /events/{id}/interaction           │ interactions│
      └───────────┘                                          └─────────────┘
```

Everything speaks through the files in [`contracts/`](contracts/): the event schema, the OpenAPI spec, and the fixtures. That is what lets five people replace five stubs at the same time.

## Folder layout

```
opentowork/
├── contracts/            shared agreements: event.schema.json, taxonomy.json, openapi.yaml, fixtures/, validate_fixtures.py
├── backend/              FastAPI service (app/main.py routes, app/db.py SQL)
├── extractor/            Python job: targets -> events -> POST ingest (SOURCES.md: every event site and how it is read)
├── frontend/             React + Vite web app (BACKEND_NEEDS.md: what it needs from the backend)
├── llm-service/          OpenAI-compatible model server stub
├── crawler/              README only: will discover event pages and emit targets.json
├── k8s/                  README only: Kubernetes manifests go here after the MVP
├── assets/logo/          brand assets (mark, wordmark, icon)
├── docs/decisions/       numbered decision records (cloud, models, architecture)
├── .github/workflows/    contracts.yml: validate fixtures + lint the OpenAPI spec
├── docker-compose.yml    the whole stack for local development
├── CLAUDE.md             project context, conventions, stub-vs-real list
└── README.md             this file
```

Each service folder has a `Dockerfile` and a `.env.example` listing the environment variables it reads.

## What each stub does

Every stub's entry file starts with a comment saying what it stubs, what it does now, and what the real version should do. In short:

| Service | Entry file | Does now | Real version |
|---|---|---|---|
| **backend** | `backend/app/main.py` | Creates tables with plain SQL on startup and seeds user 1. `POST /api/v1/events/ingest` validates each event against `contracts/event.schema.json` and upserts on `(source_id, external_id)`. `GET /feed` returns every event as an `EventCard`, newest first, no paging. `POST /events/{id}/interaction` inserts a row for user 1. No auth; everyone is user 1. | JWT auth, cursor paging, per-user ranking (MVP: weight by liked sources), RSVP endpoints, `GET /me/rsvps`, `POST /ask` with pgvector. All already specified in `contracts/openapi.yaml`. |
| **extractor** | `extractor/main.py` | Real. Reads each target through the best method available: the Localist, Trumba or Tribe API, an ICS feed, JSON-LD, or page text through llm-service. It then fixes time zones, assigns stable IDs, validates against the schema with sanity checks, and posts. Every run writes a report of accepted and rejected records. See [`extractor/README.md`](extractor/README.md). | Pagination and detail pages for LLM sources, deduplication across sources, images and emails. |
| **frontend** | `frontend/src/App.jsx` | Real UI against the real backend: sign in, Discover, event panel with I'm Going / Maybe I'll Go / Not for me, My list. A built-in mock of the backend (`src/mock.js`) is one build flag away. See [`frontend/README.md`](frontend/README.md). | Paging, `/ask`, and the display fields in [`frontend/BACKEND_NEEDS.md`](frontend/BACKEND_NEEDS.md). |
| **llm-service** | `llm-service/main.py` | `POST /v1/chat/completions` returns a fixed string; `POST /v1/embeddings` returns a fixed 768-dimension vector. OpenAI request and response shapes. | A gateway keeping these two routes while calling Gemini upstream: enforces JSON against the caller's schema, pins embeddings to 768 dimensions, owns retries, and holds the API key so no other service needs one. Stub mode remains, so `docker compose up` works without credentials. See [`docs/decisions/0001-llm-serving.md`](docs/decisions/0001-llm-serving.md). |
| **crawler** | `crawler/README.md` | Nothing yet. | Discover event pages and emit them in the `targets.json` format. |
| **k8s** | `k8s/README.md` | Nothing yet. | One manifest per service. |

## Working on it

**Replacing a stub.** Keep the contract, replace the implementation, delete the stub comment when nothing stubby is left. `docker compose up --build` must still end with the frontend showing events: scraped ones, or the fixture events with `EXTRACTOR_ARGS=--fixtures`.

**Changing a contract.** `contracts/event.schema.json` and `contracts/openapi.yaml` are agreements between services. Discuss changes with the team first, and update every consumer in the same pull request. CI validates the fixtures against the schema and lints the spec on every push:

```bash
pip install "jsonschema[format-nongpl]"
python contracts/validate_fixtures.py
npx --yes @redocly/cli@latest lint contracts/openapi.yaml
```

**Running one service outside Docker** (keep the rest in compose):

```bash
cd backend   && cp .env.example .env && pip install -r requirements.txt && uvicorn app.main:app --reload
cd frontend  && cp .env.example .env && npm install && npm run dev
cd extractor && cp .env.example .env && pip install -r requirements.txt && python main.py
```

**Conventions** and the full stub-vs-real list live in [`CLAUDE.md`](CLAUDE.md).

## Roadmap

1. **MVP.** Real extractor against the three target sites, auth, personalized feed (weight by liked sources), RSVPs.
2. **RAG.** Embed events on ingest (pgvector), `POST /ask` retrieves by similarity and the LLM answers from the results.
3. **Beyond.** Crawler that discovers sources, image and email inputs, self-hosted chat model on a GCE GPU instance via vLLM, Google Calendar, WhatsApp reminders and chatbot, Kubernetes manifests in `k8s/`.

---

*AC215, Harvard University*
