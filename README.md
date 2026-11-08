<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/yardbird-mark-dark.svg">
    <img src="assets/logo/yardbird-mark.svg" alt="Yardbird logo: a crimson bird perched on a Y-shaped branch" width="150">
  </picture>
</p>

<h1 align="center">Yardbird</h1>

<p align="center"><strong>One feed for every campus event worth knowing about.</strong></p>

Yardbird scrapes event listings from websites, uses an LLM to turn the raw pages into clean event records, classifies them, and shows each user a personalized feed they can like, dislike, skip, and RSVP to, plus a question box that answers from the events themselves. AC215 course project; the repository keeps its original name, `opentowork`.

**Current state (Milestone 3):** the app is deployed on GKE and the feed is personalized: a recommender ranks every card and says why, an engagement model learns from what people read and pass over, and Scout picks a few events a day from a short questionnaire. The recommender's training and evaluation run as a Vertex AI pipeline and are tracked in Weights & Biases, and the backend writes structured request logs to Cloud Logging. The write-up, with what changed since Milestone 2, is [`docs/milestone3/README.md`](docs/milestone3/README.md); the Milestone 2 write-up is [`docs/milestone2/README.md`](docs/milestone2/README.md).

---

## Quick start

You need Docker Desktop (or Docker Engine with the Compose plugin). Nothing else.

```bash
git clone https://github.com/llamallamapresident/opentowork.git
cd opentowork
docker compose up --build
```

Then open **http://localhost:5173**, create an account with any email and an 8+ character password, and you'll see the upcoming events the extractor just scraped. I'm Going and Maybe I'll Go save events to My list, Not for me hides them, and all of it is stored in Postgres under your account.

To see only the frontend, running on its built-in mock of the backend instead:

```bash
VITE_USE_MOCK=true docker compose up --build --no-deps frontend
```

What happened behind the scenes:

1. Postgres (with pgvector) started and passed its healthcheck.
2. The backend applied its database migrations: events, users, interactions, RSVPs, tags, keywords, the RAG index.
3. llm-service started. It calls Gemini on **Vertex AI**, billed to the project's course credit, using your gcloud login: run `gcloud auth application-default login` once (you need the Vertex AI User role on the project). Without that login it runs in **stub mode**: every model-dependent step below then does the safe thing (skips, or uses rules) rather than inventing data. To use your own AI Studio key instead, `cp .env.example .env` and uncomment `UPSTREAM_BASE_URL` and `UPSTREAM_API_KEY` there.
4. The extractor read `contracts/fixtures/targets.json` and pulled the upcoming events from SEAS, HBS, the Harvard Gazette calendar and Harvard Library, which publish structured data, and, with a key, from Career Services, HKS and the i-lab, which are read through the model. It posted the events to the backend, printed a per-source table, and exited. With no internet access, `EXTRACTOR_ARGS=--fixtures docker compose up --build` posts the 25 fixture events instead.
5. The enricher classified the events into the tag taxonomy (rules only in stub mode), then the embedder chunked and embedded them into pgvector for the Ask page (nothing in stub mode).
6. The frontend was built into static files and served by nginx. Your browser loads it and calls the backend on port 8000 with the token you get when you sign in.

Useful checks:

```bash
docker compose logs extractor                 # per-source table: found / ok / rejected / merged / new / updated
docker compose logs enricher                  # the classifier's summary; "mode": "stub" means rule tags only (no Gemini key)
docker compose logs embedder                  # the RAG index: events embedded, chunks written; nothing in stub mode
docker compose logs backend | grep "data versions"   # git commit, schema revision, taxonomy version this backend runs with
curl -i http://localhost:8000/feed            # 401: the feed needs a token
curl -X POST http://localhost:8000/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"check@example.com","password":"password123"}'   # {"token": "..."}; use /auth/login on a rerun
curl -H "Authorization: Bearer <token>" http://localhost:8000/feed   # upcoming EventCards, soonest first
curl -H "Authorization: Bearer <token>" "http://localhost:8000/feed?category=arts&tag=free"   # filtered by the tags in contracts/taxonomy.json
curl -H "Authorization: Bearer <token>" http://localhost:8000/tags   # the taxonomy, with how many upcoming events carry each tag
curl -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' \
  -d '{"question":"Any machine learning talks next week?"}' http://localhost:8000/ask   # {"answer", "events"}; 503 in stub mode
curl -H "Authorization: Bearer <token>" http://localhost:8000/me     # {"id", "email", "role"}; ADMIN_EMAILS in .env makes an account an admin
curl -H "Authorization: Bearer <token>" http://localhost:8000/admin/sources   # per-source counts (admins only, 403 otherwise)
curl http://localhost:8000/docs               # FastAPI's interactive docs
docker compose exec postgres psql -U yardbird -c "select * from rsvps"          # what I'm Going and Maybe I'll Go saved
docker compose exec postgres psql -U yardbird -c "select count(*) from event_chunks"   # the RAG index
docker compose down -v                        # stop everything and wipe the database and the extractor cache
```

| Service | URL | Notes |
|---|---|---|
| frontend | http://localhost:5173 | Static build served by nginx |
| backend | http://localhost:8000 | FastAPI, docs at `/docs` |
| llm-service | http://localhost:8001 | OpenAI-compatible gateway (stub mode without a key); the extractor, the enricher, the embedder and `/ask` call it |
| postgres | `localhost:5432` | user, password, and database are all `yardbird`; the `pgvector/pgvector:pg17` image |

## How it fits together

```
 contracts/fixtures/targets.json
            │
            ▼
      ┌───────────┐  fetch, parse, normalize, validate     ┌─────────────┐
      │ extractor │ ─────────── POST /api/v1/events/ingest ─▶│   backend   │
      └─────┬─────┘                                         │  (FastAPI)  │
            │ pages without structured data                  └──┬───────┬──┘
            ▼                                                   │ SQL   │
      ┌─────────────┐  /v1/chat/completions                     ▼       │
      │ llm-service │◀────────────────────── enricher ──▶┌─────────────┐│
      │  (gateway)  │◀── /v1/embeddings ──── embedder ──▶│  postgres   ││
      └─────────────┘◀─────────────── POST /ask ────────▶│  + pgvector ││
            │ Gemini (or vLLM later)                     └─────────────┘│
      ┌───────────┐   GET /feed, POST /ask, /events/{id}/rsvp ...       │
      │ frontend  │ ──────────────────────────────────────────────────────┘
      │  (React)  │
      └───────────┘
```

Everything speaks through the files in [`contracts/`](contracts/): the event schema, the tag taxonomy, the OpenAPI spec, and the fixtures. That is what lets five people work on five services at the same time.

## Folder layout

```
opentowork/
├── contracts/            shared agreements: event.schema.json, taxonomy.json, openapi.yaml, fixtures/, validate_fixtures.py
├── backend/              FastAPI service: app/main.py routes, app/db.py SQL, app/enrich.py classifier, app/rag.py RAG, alembic/ migrations, eval/
├── extractor/            Python job: targets -> events -> POST ingest (SOURCES.md: every event site and how it is read)
├── frontend/             React + Vite web app (DESIGN.md: the screens; BACKEND_NEEDS.md: what it needs from the backend)
├── llm-service/          OpenAI-compatible gateway in front of Gemini (eval/: measured JSON reliability)
├── recommender/          the ranking math (Pecking Order, the engagement model), a pure package; DESIGN.md, PLAN.md
├── synthetic/            simulated users with known tastes, run against the recommender to measure it; W&B tracking
├── pipelines/            Vertex AI pipeline definitions: the recommender's simulate, evaluate and publish
├── crawler/              README only: will discover event pages and emit targets.json
├── k8s/                  Kubernetes manifests, one per service, and the GKE deploy script
├── docs/decisions/       numbered decision records (LLM serving, tagging, RAG, Vertex AI, retrieval, engagement signals, reasons)
├── docs/data-versioning.md   which data version each container uses, and how to trace a row to its run
├── docs/monitoring.md    what is logged and monitored, and where to look
├── docs/milestone2/      the Milestone 2 write-up with run logs and the retrieval example
├── docs/milestone3/      the Milestone 3 write-up: training, the pipeline, deployment, monitoring, the API
├── assets/logo/          brand assets (mark, wordmark, icon)
├── .github/workflows/    contracts, backend (with Postgres), extractor, llm-service, recommender, synthetic and pipelines checks
├── docker-compose.yml    the whole stack for local development
├── CLAUDE.md             project context, conventions, stub-vs-real list
└── README.md             this file
```

Each Python service has a `pyproject.toml` and `uv.lock` (managed with [uv](https://docs.astral.sh/uv/)), a `Dockerfile` that installs from that lock, and a `.env.example` listing the environment variables it reads. The frontend has `package.json` and `package-lock.json`.

## What each service does

| Service | Entry | Does now | Still to do |
|---|---|---|---|
| **backend** | `backend/app/main.py` | Every route in `contracts/openapi.yaml`: register and login (Argon2, JWTs), ingest with schema validation and upsert, the per-user feed with tag filters, interactions, RSVPs, the taxonomy with counts, the admin area (overrides that survive re-scrapes, hide, duplicates, manual events, sources, users, keywords), the classifier (`python -m app.enrich`), the RAG index (`python -m app.rag`) and `POST /ask`, the ranked feed with reasons and `POST /signals` (`app/ranking.py`), Scout (`/me/profile`, `/me/picks`), one structured log line per request. Alembic migrations run on container start. | Paging over the ranked order; a service credential on ingest. |
| **extractor** | `extractor/main.py` | Reads each target through the best method available (Localist, Trumba or Tribe API, ICS, JSON-LD, or page text through llm-service, every page of a listing plus each event's own page), fixes time zones, dedupes series and cross-source repeats, assigns controlled tags, validates against the schema, posts, and writes a run report with its provenance. See [`extractor/README.md`](extractor/README.md). | Images and emails as inputs; sites that block Python clients. |
| **frontend** | `frontend/src/App.jsx` | Sign in, Discover with search, type and tag filters, the By date view and Jump to day, multi-day events on their own page, the event panel with the three decisions and calendar links, My list, Ask (`/chat`), and the admin pages under `/manage`. A built-in mock of the backend is one build flag away. See [`frontend/README.md`](frontend/README.md). | Paging; the display fields in [`frontend/BACKEND_NEEDS.md`](frontend/BACKEND_NEEDS.md). |
| **llm-service** | `llm-service/main.py` | A gateway: OpenAI-shaped `POST /v1/chat/completions` and `POST /v1/embeddings` in, Gemini's native API out. Enforces JSON against the caller's schema, pins embeddings to 768 dimensions, owns retries, holds the key. Stub mode without a key, so compose and CI need no secret. See [`docs/decisions/0001-llm-serving.md`](docs/decisions/0001-llm-serving.md). | Chat on self-hosted vLLM (phase 2). |
| **k8s** | `k8s/README.md` | A manifest per service, CronJobs for the extractor, enricher, embedder and ranker, one Ingress, and `deploy-gke.sh` for GKE Autopilot. | The crawler, when it exists. |
| **crawler** | `crawler/README.md` | Nothing yet. | Discover event pages and emit them in the `targets.json` format. |

## Working on it

**Changing a contract.** `contracts/event.schema.json`, `contracts/taxonomy.json` and `contracts/openapi.yaml` are agreements between services. Discuss changes with the team first, and update every consumer in the same pull request. CI validates the fixtures against the schema and lints the spec on every push:

```bash
pip install "jsonschema[format-nongpl]"
python contracts/validate_fixtures.py
npx --yes @redocly/cli@latest lint contracts/openapi.yaml
```

**Development mode: edit without rebuilding.** `docker-compose.dev.yml` mounts your source folders into the containers. The backend and llm-service reload on save, the frontend runs Vite's dev server (the page updates as you type), and the one-shot jobs run your current code when you rerun them:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
# or put COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml in the root .env, then plain `docker compose up`
docker compose run --rm --no-deps embedder        # reruns a one-shot with your edits, no --build
```

Only new dependencies (`pyproject.toml`, `uv.lock`, `package.json`) or a Dockerfile change need `up --build -V`. If saves are not noticed (Windows with the repo outside WSL), set `DEV_POLLING=true` in `.env`. Details are at the top of the file.

**Running one service outside Docker** (keep the rest in compose). Install [uv](https://docs.astral.sh/uv/) once; `uv sync` creates the service's `.venv` from its lockfile.

```bash
cd backend     && cp .env.example .env && uv sync && uv run uvicorn app.main:app --reload
cd frontend    && cp .env.example .env && npm install && npm run dev
cd extractor   && cp .env.example .env && uv sync && uv run python main.py
cd llm-service && uv sync && uv run uvicorn main:app --port 8001 --env-file .env
```

**Tests.** `uv run pytest` in `backend/` (against `docker compose up -d postgres`), `extractor/`, `llm-service/`, `recommender/`, `synthetic/` and `pipelines/`; `npm test` in `frontend/`. The same suites run in CI.

**Training, the pipeline and monitoring.** Track a simulation in W&B: `cd synthetic && uv sync --extra tracking && uv run --env-file ../.env python -m synth simulate`. Run the recommender's workflow on Vertex AI: [`pipelines/README.md`](pipelines/README.md). Deploy to GKE: [`k8s/README.md`](k8s/README.md). Read the logs: [`docs/monitoring.md`](docs/monitoring.md).

**Conventions** and the full status list live in [`CLAUDE.md`](CLAUDE.md). Which data version each container uses, and how to trace any stored event back to the run and commit that produced it, is in [`docs/data-versioning.md`](docs/data-versioning.md).

## Roadmap

1. **MVP (done).** Real extractor against seven Harvard sources, auth, feed, RSVPs, tags and the classifier, the admin area.
2. **RAG (done, measured).** Events are chunked and embedded after ingest; `POST /ask` retrieves by vector, full-text or hybrid search and the model answers from the results, scored on 33 labelled questions ([`backend/eval/RETRIEVAL_REPORT.md`](backend/eval/RETRIEVAL_REPORT.md)).
3. **Recommender (done, measured on synthetic users).** `/feed` is ranked from hearts, RSVPs, passes and reading time, with a reason on every card, and Scout picks from a questionnaire. Next: real users, so the engagement model's nightly refit has data, and paging over the ranked order.
4. **Beyond.** A crawler that discovers sources, image and email inputs, the self-hosted chat model on a GCE GPU instance via vLLM, Google Calendar, WhatsApp reminders and chatbot.

---

*AC215, Harvard University*
