<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/yardbird-mark-dark.svg">
    <img src="assets/logo/yardbird-mark.svg" alt="Yardbird logo: a crimson bird perched on a Y-shaped branch" width="150">
  </picture>
</p>

<h1 align="center">Yardbird</h1>

<p align="center"><strong>One feed for every campus event worth knowing about.</strong></p>

Yardbird scrapes event listings from websites, uses an LLM to turn the raw pages into clean event records, classifies them, and shows each user a personalized feed they can like, dislike, skip, and RSVP to, plus an assistant that answers questions with events and offers a few picks a day. AC215 course project; the repository keeps its original name, `opentowork`.

**Current state:** the app runs end to end from one command (`docker compose up --build`: website at http://localhost:5173, API at http://localhost:8000, no keys needed). Students get a feed ranked to their tastes with a reason on every card (Discover and Catalog, with a map), an assistant that answers questions with events (Chat), their own plans (Saved) and their friends' (Social), and a few picks a day, in the app, by email each morning if they ask for it, and from a WhatsApp chatbot that also reminds them before events they're going to. Events come from 15 Harvard calendars, read through their APIs or by Gemini, and a crawler proposes new sources every two weeks.

Each milestone's deliverables, as submitted, are on their own branch; `main` has all of them and what came after:

| Milestone | Branch | Write-up |
|---|---|---|
| 2 · A reproducible, containerized pipeline | `main` | [`docs/milestone2/README.md`](docs/milestone2/README.md) |
| 3 · Training, the Vertex AI pipeline, deployment on GKE, monitoring | [`milestone3`](https://github.com/llamallamapresident/AC215_opentowork/tree/milestone3) | [`docs/milestone3/README.md`](https://github.com/llamallamapresident/AC215_opentowork/blob/milestone3/docs/milestone3/README.md) |
| 4 · Design and development: the design document, CI, unit, integration and system tests | [`milestone4`](https://github.com/llamallamapresident/AC215_opentowork/tree/milestone4) | [`docs/milestone4/README.md`](https://github.com/llamallamapresident/AC215_opentowork/blob/milestone4/docs/milestone4/README.md), [`docs/testing.md`](https://github.com/llamallamapresident/AC215_opentowork/blob/milestone4/docs/testing.md), [demo](https://github.com/llamallamapresident/AC215_opentowork/blob/milestone4/docs/milestone4/screenshots/demo.gif) |
| 5 · Kubernetes with scaling, CI/CD (deploy on merge), the gated ML workflow | `main` | [`docs/milestone5/README.md`](docs/milestone5/README.md): [kubernetes](docs/milestone5/kubernetes.md), [CI/CD](docs/milestone5/cicd.md), [coverage](docs/milestone5/coverage.md), [ML workflow](docs/milestone5/ml-workflow.md) |

---

## Quick start

You need Docker Desktop (or Docker Engine with the Compose plugin). Nothing else.

```bash
git clone https://github.com/llamallamapresident/AC215_opentowork.git
cd AC215_opentowork
docker compose up --build
```

Then open **http://localhost:5173**, create an account with any email, a username and an 8+ character password, and you'll see the upcoming events the extractor just scraped: Discover (a swipe deck), Catalog (a list and a map), Social (your friends' plans), Chat (the assistant) and Saved (your own plans). I'll go and Maybe save events to your plans, ♥ Interested asks for more like it, Not for me hides them, and all of it is stored in Postgres under your account.

To see only the frontend, running on its built-in mock of the backend instead:

```bash
VITE_USE_MOCK=true docker compose up --build --no-deps frontend
```

What happened behind the scenes:

1. Postgres (with pgvector) started and passed its healthcheck.
2. The backend applied its database migrations: events, users, interactions, RSVPs, tags, keywords, the RAG index.
3. llm-service started. It calls Gemini on **Vertex AI**, billed to the project's course credit, using your gcloud login: run `gcloud auth application-default login` once (you need the Vertex AI User role on the project). Without that login it runs in **stub mode**: every model-dependent step below then does the safe thing (skips, or uses rules) rather than inventing data. To use your own AI Studio key instead, `cp .env.example .env` and uncomment `UPSTREAM_BASE_URL` and `UPSTREAM_API_KEY` there.
4. The extractor read the 15 sources in `contracts/fixtures/targets.json`: the five that publish structured data (SEAS, HBS, the Harvard Gazette calendar, Harvard Library, Harvard Forest) directly, and the other ten (Career Services, HKS, the i-lab, the Art Museums and more) through the model, which needs the gcloud login or a key. It posted the events to the backend, printed a per-source table, and exited. With no internet access, `EXTRACTOR_ARGS=--fixtures docker compose up --build` posts the 25 fixture events instead; their dates are fixed, so once they pass the feed (upcoming events only) shows none of them, while the frontend's mock (`VITE_USE_MOCK=true`) moves them forward.
5. The enricher classified the events into the tag taxonomy (rules only in stub mode), then the embedder chunked and embedded them into pgvector for the assistant's retrieval (nothing in stub mode).
6. The frontend was built into static files and served by nginx. Your browser loads it and calls the backend on port 8000 with the token you get when you sign in.

Useful checks:

```bash
docker compose logs extractor                 # per-source table: found / ok / rejected / merged / new / updated
docker compose logs enricher                  # the classifier's summary; "mode": "stub" means rule tags only (no Gemini key)
docker compose logs embedder                  # the RAG index: events embedded, chunks written; nothing in stub mode
docker compose logs backend | grep "data versions"   # git commit, schema revision, taxonomy version this backend runs with
curl -i http://localhost:8000/feed            # 401: the feed needs a token
curl -X POST http://localhost:8000/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"check@example.com","username":"check","password":"password123"}'   # {"token": "..."}; use /auth/login on a rerun
curl -H "Authorization: Bearer <token>" http://localhost:8000/feed   # upcoming EventCards in the recommender's order (?sort=soonest for soonest first)
curl -H "Authorization: Bearer <token>" "http://localhost:8000/feed?category=arts&tag=free"   # filtered by the tags in contracts/taxonomy.json
curl -H "Authorization: Bearer <token>" http://localhost:8000/tags   # the taxonomy, with how many upcoming events carry each tag
curl -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' \
  -d '{"question":"Any machine learning talks next week?"}' http://localhost:8000/ask   # the assistant: {"status", "answer", "picks", "more", "plan", ...}; status "no_model" in stub mode, never 503
curl -H "Authorization: Bearer <token>" http://localhost:8000/me     # {"id", "email", "username", "role", "onboarded", "incoming_requests"}; ADMIN_EMAILS in .env makes an account an admin
curl -H "Authorization: Bearer <token>" http://localhost:8000/admin/sources   # per-source counts (admins only, 403 otherwise)
curl http://localhost:8000/docs               # FastAPI's interactive docs
docker compose exec postgres psql -U yardbird -c "select * from rsvps"          # what I'll go and Maybe saved
docker compose exec postgres psql -U yardbird -c "select count(*) from event_chunks"   # the RAG index
docker compose down -v                        # stop everything and wipe the database (the model caches in .cache/ stay)
```

| Service | URL | Notes |
|---|---|---|
| frontend | http://localhost:5173 | Static build served by nginx |
| backend | http://localhost:8000 | FastAPI, docs at `/docs` |
| llm-service | http://localhost:8001 | OpenAI-compatible gateway (stub mode without a key); the extractor, the enricher, the embedder and the assistant (`/ask`, `/me/picks`) call it |
| postgres | `localhost:5432` | user, password, and database are all `yardbird`; the `pgvector/pgvector:pg17` image |
| mailpit | http://localhost:8025 | Catches the daily email in development (SMTP on 1025); nothing leaves your machine |

Notifications (the daily email, the WhatsApp chatbot and RSVP reminders) are off until configured.
Try them with no accounts (`docker compose --profile notify run --rm digest`, then Mailpit; a pretend
WhatsApp phone with `--profile whatsapp-dev`), or set them up for real, free for a demo:
[`docs/notifications-setup.md`](docs/notifications-setup.md).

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
├── backend/              FastAPI service: app/main.py routes, app/db.py SQL, app/enrich.py classifier, app/rag.py RAG, app/assistant.py the assistant, app/ranking.py the feed's ranking, app/digest.py + app/whatsapp.py notifications, alembic/ migrations, eval/
├── extractor/            Python job: targets -> events -> POST ingest (SOURCES.md: every event site and how it is read)
├── frontend/             React + Vite web app (DESIGN.md: the screens; BACKEND_NEEDS.md: what it needs from the backend)
├── llm-service/          OpenAI-compatible gateway in front of Gemini (eval/: measured JSON reliability)
├── recommender/          the ranking math (Pecking Order, the engagement model), a pure package; DESIGN.md, PLAN.md
├── synthetic/            simulated users with known tastes, run against the recommender to measure it
├── pipelines/            Vertex AI pipeline definitions: the recommender's (README.md) and the extractor's (EXTRACTOR.md)
├── crawler/              finds new event listings every two weeks and proposes them as sources
├── e2e/                  Playwright system tests against the running stack, on a throwaway copy of it
├── k8s/                  Kubernetes manifests, one per service, and the GKE deploy script
├── docs/decisions/       numbered decision records (LLM serving, tagging, RAG, Vertex AI, retrieval, engagement signals, reasons, the revamp, the assistant, notifications)
├── docs/notifications-setup.md   the accounts and steps the daily email and WhatsApp need (free for a demo)
├── docs/data-versioning.md   which data version each container uses, and how to trace a row to its run
├── docs/monitoring.md, docs/testing.md   what is logged and where; every test suite and how to run it
├── docs/milestone2/, docs/milestone3/, docs/milestone4/   the milestone write-ups
├── assets/logo/          brand assets (mark, wordmark, icon)
├── .github/workflows/    lint, frontend, contracts, backend (with Postgres and coverage), e2e, extractor, llm-service, recommender, crawler, synthetic and pipelines checks; the crawl
├── docker-compose.yml    the whole stack for local development
├── CLAUDE.md             project context, conventions, stub-vs-real list
└── README.md             this file
```

Each Python service has a `pyproject.toml` and `uv.lock` (managed with [uv](https://docs.astral.sh/uv/)), a `Dockerfile` that installs from that lock, and a `.env.example` listing the environment variables it reads. The frontend has `package.json` and `package-lock.json`.

## Components

Every component has its own README, each opening with the same **At a glance** table: what it
is, how to run it, where the code is, configuration, tests, and its container.

| Component | What it is | Container | README | Tests |
|---|---|---|---|---|
| **frontend** | The React website: Discover, Catalog (list and map), Social, Chat, Saved, the quiz, Profile, admin | `frontend/Dockerfile` (nginx), :5173 | [`frontend/README.md`](frontend/README.md) | Vitest (`npm test`) |
| **backend** | The FastAPI API: accounts, the ranked feed, decisions and signals, the assistant, daily picks, friends, admin, notifications (the daily email, WhatsApp); also runs the classify, embed, re-rank, digest and reminder jobs | `backend/Dockerfile`, :8000 (same image for `enricher`, `embedder`, `ranker`, `digest`, `reminders`) | [`backend/README.md`](backend/README.md) | pytest against Postgres |
| **llm-service** | The model gateway: OpenAI-compatible in, Gemini (Vertex AI or AI Studio) out; schemas, retries, cache, stub mode | `llm-service/Dockerfile`, :8001 | [`llm-service/README.md`](llm-service/README.md) | pytest |
| **extractor** | Reads every source (APIs, feeds, pages through the LLM), normalizes, validates, geocodes, posts to the backend | `extractor/Dockerfile` (one-shot) | [`extractor/README.md`](extractor/README.md) | pytest on saved pages |
| **crawler** | Finds new event listings every two weeks and proposes them as sources | `crawler/Dockerfile` (`--profile crawl`) | [`crawler/README.md`](crawler/README.md) | pytest |
| **recommender** | Pecking Order and the engagement model, a pure Python package the backend imports | none (inside the backend image) | [`recommender/README.md`](recommender/README.md) | pytest |
| **synthetic** | Simulated students that measure the ranking; the pipeline's training step | `synthetic/Dockerfile` (the pipeline's steps) | [`synthetic/README.md`](synthetic/README.md) | pytest + quick simulation |
| **pipelines** | Vertex AI Pipelines: training and gating the engagement model, and the extractor's run | runs the synthetic and extractor images | [`pipelines/README.md`](pipelines/README.md), [`pipelines/EXTRACTOR.md`](pipelines/EXTRACTOR.md) | pytest |
| **e2e** | System tests: the API over HTTP and the website in a real browser, at desktop and phone sizes | none (Playwright on the host, against a throwaway stack) | [`e2e/README.md`](e2e/README.md) | Playwright |
| **postgres** | Postgres 17 with pgvector | `pgvector/pgvector:pg17`, :5432 | (schema in `backend/alembic/`) | used by the backend's tests |
| **contracts** | The agreements: event and profile schemas, taxonomy, `openapi.yaml`, fixtures | none | [`contracts/README.md`](contracts/README.md) | `validate_fixtures.py`, Redocly |
| **k8s** | One manifest per service, the backend's autoscaler, CronJobs, the Ingress, `deploy-gke.sh` (build, apply, rollout, a domain with HTTPS), the scaling demo's load generator | the images above, on GKE; deployed by `.github/workflows/deploy.yml` on every merge to `main` | [`k8s/README.md`](k8s/README.md) | pytest on the manifests and scripts (`k8s/tests`); deployed and checked on GKE |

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

**Tests.** `uv run pytest` in `backend/` (against `docker compose up -d postgres`; it runs in its own `yardbird_test` database), `extractor/`, `llm-service/`, `recommender/`, `crawler/`, `synthetic/` and `pipelines/`; `npm test` in `frontend/`; `uvx ruff@0.17.6 check .` and `npm run lint` for lint. The same suites run in CI, with coverage. Every suite: [`docs/testing.md`](docs/testing.md). The browser system tests run on a throwaway copy of the stack, never the one you develop against:

```bash
cd e2e && npm ci && npx playwright install chromium
npm run stack:up && npx playwright test && npm run stack:down
```

**Training, the pipeline, deploying and monitoring** are in the [Milestone 3 write-up](docs/milestone3/README.md).

**Conventions** and the full status list live in [`CLAUDE.md`](CLAUDE.md). Which data version each container uses, and how to trace any stored event back to the run and commit that produced it, is in [`docs/data-versioning.md`](docs/data-versioning.md).

## Roadmap

1. **MVP (done).** Real extractor against seven Harvard sources, auth, feed, RSVPs, tags and the classifier, the admin area.
2. **RAG and the assistant (done).** Events are chunked and embedded after ingest; retrieval is measured on a labelled question set ([`docs/decisions/0005-fts-retrieval.md`](docs/decisions/0005-fts-retrieval.md)). Since 2026-11-18 `POST /ask` is an assistant: a planner call, code that filters and gathers candidates by taste and by retrieval, and a composer call that picks among them ([`docs/decisions/0009-assistant.md`](docs/decisions/0009-assistant.md)).
3. **Recommender (done, measured on synthetic users).** `/feed` is ranked from hearts, RSVPs, passes and reading time, with a reason on every card. Next: real users, so the engagement model's nightly refit has data, and paging over the ranked order.
4. **Deployment and operations (done, Milestone 3).** The engagement model trained and gated in a Vertex AI pipeline and tracked in W&B; the app on GKE; structured request logs; a crawler that proposes new sources every two weeks.
5. **Design and development (done, Milestone 4).** The design document, CI that builds, lints and tests every push, system tests in a real browser, 94% backend coverage, consistent READMEs.
6. **Notifications (done).** The daily picks by email (opt-in, 7:30 AM New York time, with I'll go, Interested and Not for me buttons) and WhatsApp: the assistant as a chatbot and reminders before events you're going to, run for real on Meta's test number ([`docs/decisions/0010-notifications.md`](docs/decisions/0010-notifications.md), setup in [`docs/notifications-setup.md`](docs/notifications-setup.md)).
7. **Deployment, CI/CD and the ML workflow (Milestone 5).** Every merge to `main` tested and deployed to GKE (rolled back if unhealthy), the API autoscaling with load, the engagement model retrained nightly on new data and on Vertex AI when its code changes, deployed only past its gate ([`docs/milestone5/README.md`](docs/milestone5/README.md)).
8. **Next.** Crawling beyond Harvard, weighted by location and by how often a source fails; a recommender that adapts faster and explains itself more clearly; a cleaner frontend, starting with the filters; splitting the frontend into smaller modules.

---

*AC215, Harvard University*
