<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/yardbird-mark-dark.svg">
    <img src="assets/logo/yardbird-mark.svg" alt="Yardbird logo: a crimson bird perched on a Y-shaped branch" width="150">
  </picture>
</p>

<h1 align="center">Yardbird</h1>

<p align="center"><strong>One feed for every campus event worth knowing about.</strong></p>

Yardbird scrapes event listings from websites, uses an LLM to turn the raw pages into clean event records, classifies them, and shows each user a personalized feed they can like, dislike, skip, and RSVP to, plus an assistant that answers questions with events and offers a few picks a day. AC215 course project; the repository keeps its original name, `opentowork`.

**Current state (Milestone 4):** the full application runs locally with one command (`docker compose up --build`: website at http://localhost:5173, API at http://localhost:8000, no keys needed) and every commit is built, linted and tested in CI: unit and integration tests in every service, Playwright system tests against the whole stack in a browser, and backend coverage of 96% (CI fails under 50%). The design document (UI, architecture, data flow, sequence, API, code organization) is [`docs/milestone4/README.md`](docs/milestone4/README.md) and the test documentation [`docs/testing.md`](docs/testing.md). Milestone 3 (training on Vertex AI, W&B, the pipeline, GKE, monitoring) is [below](#milestone-3) and in [`docs/milestone3/README.md`](docs/milestone3/README.md); Milestone 2 in [`docs/milestone2/README.md`](docs/milestone2/README.md).

---

## Milestone 4

A 20-second demo of the main flow: [`docs/milestone4/screenshots/demo.gif`](docs/milestone4/screenshots/demo.gif).
The design document is [`docs/milestone4/README.md`](docs/milestone4/README.md): the user
interface (wireframes, screens, primary flows), solution and technical architecture, the data
flow and a sequence diagram, the API contract summary and the code organization. Testing is
documented in [`docs/testing.md`](docs/testing.md).

| Milestone 4 asks for | What we have | Where |
|---|---|---|
| App design and code organization | Frontend, backend and data science in separate projects that meet only through `contracts/` | [`docs/milestone4/README.md`](docs/milestone4/README.md) |
| APIs and a frontend, end to end | FastAPI (42 operations, `contracts/openapi.yaml`) and the React app: Discover, Catalog with a map, Social, Chat (the assistant, with event cards as its sources), Saved; loading, empty and error states throughout | `backend/`, `frontend/`, [screens](docs/milestone4/README.md#screens) |
| Containerized, one command | `docker compose up --build`; no `.env` or keys needed (the model gateway falls back to stub mode) | [Quick start](#quick-start) |
| CI: build and lint | `vite build`, every Docker image, `uv sync --frozen` per service; ruff over all Python, ESLint over the frontend, Redocly over the API spec | `.github/workflows/` |
| Unit, integration, system tests | ~1,360 tests: pytest in every Python service (the backend's against a real Postgres), Vitest for the frontend, Playwright for the whole stack (API and browser, desktop and phone) | [`docs/testing.md`](docs/testing.md) |
| Coverage of at least 50% | Backend 96%, enforced in CI and reported in each run's summary; frontend 77% | `backend.yml`, `frontend.yml` |

```bash
docker compose up -d --build --wait postgres backend llm-service frontend
cd e2e && npm ci && npx playwright install chromium && npx playwright test   # the system tests
```

---

## Milestone 3

The full write-up is [`docs/milestone3/README.md`](docs/milestone3/README.md). Screenshots of the running system (a W&B run, the Vertex AI pipeline run, the deployed app answering `curl`, the request lines in Cloud Logging) are in [`docs/milestone3/screenshots/`](docs/milestone3/screenshots/).

### What changed since Milestone 2

| Area | What changed | Where |
|---|---|---|
| **Experiment tracking** (new) | Every simulation of the recommender can log its settings, per-day curves, the engagement model's fit and its result files to Weights & Biases | `synthetic/synth/tracking.py` |
| **ML pipeline** (new) | `yardbird-recommender` on Vertex AI Pipelines: simulate and train, evaluate and gate, publish the results to Cloud Storage when the gate passes | `pipelines/`, `synthetic/synth/evaluate.py`, `synthetic/Dockerfile` |
| **Extractor pipeline** (new) | `yardbird-extractor`: the nightly extraction as a Vertex AI pipeline (extract, gate, publish, post when given a backend URL), with the extractor's cache on the bucket. Run locally with the same steps; not yet run on Vertex | `pipelines/extractor_pipeline.py`, `pipelines/EXTRACTOR.md` |
| **Monitoring** (new) | One structured JSON line per backend request, stored by Cloud Logging as a structured entry; the backend's own log lines reach Cloud Logging too (they were dropped before) | `backend/app/requestlog.py`, [`docs/monitoring.md`](docs/monitoring.md) |
| Deployment | The app shown in the screenshots runs on GKE Autopilot behind one public Ingress. Gemini is reached through Vertex AI with Workload Identity (no key in the cluster). A fourth nightly job refits the ranking, and `/signals` is routed | `k8s/`, decision 0004 |
| Recommender | `/feed` is ranked: per-user tastes over each event's topics, keywords and source, shrunk toward the crowd; implicit signals (reading time, panel opens, link clicks, passes) through the engagement model; exploration slots; a reason on every card | `recommender/`, `backend/app/ranking.py`, decisions 0006 and 0007 |
| Scout | A short questionnaire for new accounts, then one model call a day that picks a few events with a reason each (since Milestone 4: the quiz and the daily picks) | `backend/app/assistant.py` (was `scout.py`), `/me/profile`, `/me/picks` |
| Evaluation | Synthetic users with known tastes, run against the real recommender code on eight campuses, compared with random, chronological and crowd feeds | `synthetic/`, `synthetic/results/report.md` |
| RAG | Full-text and hybrid retrieval next to vector search, measured on 33 labelled questions | `backend/eval/RETRIEVAL_REPORT.md`, decision 0005 |
| Extractor | `--discover` proposes a target for a new site and `--heal` a fix for a broken one; each run is compared with the source's history and drops are flagged | `extractor/discover.py`, `extractor/history.py` |
| App | The questionnaire, the Discover deck as the landing page, Catalog, AI Recommendations, Settings with a light theme, `/feed` paging by cursor | `frontend/` |

### What is trained

The model we train is the recommender's **engagement model** (`recommender/recommender/engagement.py`): a logistic regression with seven weights that turns implicit signals into the probability that a user hearts or RSVPs to an event. It trains in two places: nightly on real signals in production (`python -m app.ranking --offline`, the `ranker` CronJob, once 300 user-event pairs exist; until then its hand-set priors are the model), and on the synthetic population inside the pipeline, which is where a change to the ranking is measured before it ships. It fits in well under a second on one CPU, so there is no GPU or multi-GPU setup. The LLM work (extraction, classification, RAG, Scout) uses Gemini as it is, through `llm-service`.

### Reproduce a training run (W&B)

```bash
cd synthetic
uv sync --extra tracking                                     # adds wandb
# put WANDB_API_KEY (and WANDB_ENTITY=dwang22-harvard-university for the team project) in the repo-root .env
uv run --env-file ../.env python -m synth simulate           # full size: 200 users, 600 events, 30 days, 8 campuses
uv run --env-file ../.env python -m synth simulate --quick   # CI size, seconds
uv run python -m synth evaluate --results results            # the pipeline's gate on that run; exit 1 on a fail
```

Without a key nothing is logged and nothing else changes. The seeds are fixed, so the same settings at the same commit give the same numbers: the Vertex run in the screenshots matches the committed `synthetic/results/` exactly (engagement fit AUC 0.7784 against the priors' 0.7743 on 1,500 pairs). Runs: https://wandb.ai/dwang22-harvard-university/yardbird.

### Run the ML pipeline (Vertex AI)

```
simulate and train  ->  evaluate and gate  ->  [gate passed]  ->  publish to gs://yardbird-ac215-pipelines/synthetic/
```

```bash
# The image every step runs; rebuild after a change to synthetic/ or recommender/
TAG=$(git rev-parse --short HEAD); REGISTRY=us-central1-docker.pkg.dev/yardbird-ac215/yardbird
docker build -f synthetic/Dockerfile --platform linux/amd64 --build-arg GIT_COMMIT=$TAG \
    -t $REGISTRY/synthetic:$TAG -t $REGISTRY/synthetic:latest .
docker push $REGISTRY/synthetic:$TAG && docker push $REGISTRY/synthetic:latest

cd pipelines && uv sync
uv run pytest -q                                   # the spec compiles to this graph; no GCP needed
uv run python recommender_pipeline.py submit --bucket yardbird-ac215-pipelines \
    --service-account yardbird-pipelines@yardbird-ac215.iam.gserviceaccount.com [--quick] [--wait]
```

Each run shows up in the Cloud console under Vertex AI → Pipelines (region `us-central1`) and in W&B with the gate's verdict. The gate: the personalized feed beats the crowd feed by at least 10% and beats the chronological feed, the refit's AUC is no worse than the priors', and the stored totals equal a rebuild. The one-time setup (bucket, service account, the W&B key in Secret Manager) is in [`pipelines/README.md`](pipelines/README.md).

### Deploy

The app runs on **GKE Autopilot** rather than Cloud Run: it is not one model endpoint but a database, the API, the model gateway and four nightly jobs that run next to each other, which one cluster provides, and our Milestone 1 feedback recommended Kubernetes for the deployment. The public endpoint is the cluster's Ingress.

```bash
./k8s/deploy-gke.sh vertex-iam   # once: lets llm-service call Vertex AI through Workload Identity
./k8s/deploy-gke.sh build        # build every image for linux/amd64, push to Artifact Registry tagged with the commit
./k8s/deploy-gke.sh apply        # apply k8s/ with those tags
./k8s/deploy-gke.sh url          # the public address
kubectl -n yardbird create job --from=cronjob/extractor extractor-manual   # fill a new database now rather than at 07:00 UTC
                                                                            # (then enricher, embedder and ranker the same way)
./k8s/deploy-gke.sh destroy      # tear the cluster down: it costs about $1-1.50 a day while up
```

Redeploying is `build` then `apply` again: images are tagged with the commit, so the pods restart on the new code. Creating the cluster, the secrets and everything else that happens once are in [`k8s/README.md`](k8s/README.md) and [`k8s/SECRETS.md`](k8s/SECRETS.md).

### The API

The backend implements [`contracts/openapi.yaml`](contracts/openapi.yaml) (25 paths, linted in CI; FastAPI's interactive docs at `/docs` locally). Every route but `/health`, `/auth/*` and ingest needs a bearer token. The routes that serve model output:

| Route | Input → output | Model behind it |
|---|---|---|
| `GET /feed` | `?sort=recommended` (default) or `soonest`, filters `category`, `tag` → EventCards, each with `reason` and `reasons` | The ranking with the engagement model |
| `POST /signals` | `{"signals": [{"event_id", "kind", "surface", "ms", "position"}]}` → 204 | Records what the engagement model learns from |
| `PUT /me/profile`, `POST /me/picks` | the quiz's picks; then → `{"status", "mode", "picks": [{"event", "why"}], ...}` | The daily picks: Gemini chooses among the ranking's strongest matches |
| `POST /ask` | `{"question"}` → `{"status", "answer", "picks": [{"event", "why", "via"}], "plan", "more", ...}` | The assistant: a planner call, the plan run in code over pgvector and the ranking, a composer call |

The examples below are updated for the current API (Milestone 4); the full set is in [`docs/milestone4/README.md` §6](docs/milestone4/README.md#6-api-contract-summary).

```bash
API=http://localhost:8000
TOKEN=$(curl -s -H 'Content-Type: application/json' \
  -d '{"email":"you@college.edu","username":"you","password":"a-long-password"}' \
  $API/auth/register | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')   # POST /auth/login (email, password) on a rerun
AUTH="Authorization: Bearer $TOKEN"

curl -s -H "$AUTH" $API/feed                                     # ranked EventCards, each with reasons
curl -s -X PUT -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"categories":["arts"],"less_categories":["career"]}' $API/me/profile     # stated preferences
EVENT=$(curl -s -H "$AUTH" "$API/feed?sort=soonest&limit=1" | python3 -c 'import sys,json; print(json.load(sys.stdin)["events"][0]["id"])')
curl -s -X POST -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"status":"going"}' $API/events/$EVENT/rsvp                # 204: I'll go
curl -s -H "$AUTH" $API/me/plans                                 # the event, rsvp_status "going"
curl -s -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"signals\":[{\"event_id\":$EVENT,\"kind\":\"dwell\",\"ms\":5200,\"surface\":\"deck\",\"position\":0}]}" $API/signals   # 204
curl -s -X POST -H "$AUTH" $API/me/picks                         # {"status","mode","picks":[{"event","why"}],...}
curl -s -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"question":"any art or music events this week?"}' $API/ask   # {"status","answer","picks":[{"event","why","via"}],"plan","more",...}
```

Without Google credentials (stub mode) `/ask` and `/me/picks` still answer, with `status: no_model` and `mode: fallback`, never a 503. **Tests:** the backend suite runs against Postgres with pgvector in CI (`backend.yml`) and covers auth, the feed and its ranking, signals, RSVPs, the assistant and the daily picks, RAG against a fake gateway, admin and the request log. The pipeline spec, the W&B logging and the gate have their own (`pipelines/tests/`, `synthetic/tests/test_tracking.py`, `synthetic/tests/test_evaluate.py`).

### Monitoring

The backend writes one JSON line per request (the route template, status and latency; no ids, query strings or tokens), which Cloud Logging stores as a structured entry. Kubernetes probes `/health`, which checks the database. Every nightly job ends with a JSON summary, and the extractor flags sources whose counts drop. Pipeline runs and their verdicts are in Vertex AI and W&B. The Logs Explorer queries and `kubectl` commands are in [`docs/monitoring.md`](docs/monitoring.md).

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
├── backend/              FastAPI service: app/main.py routes, app/db.py SQL, app/enrich.py classifier, app/rag.py RAG, app/assistant.py the assistant, app/ranking.py the feed's ranking, alembic/ migrations, eval/
├── extractor/            Python job: targets -> events -> POST ingest (SOURCES.md: every event site and how it is read)
├── frontend/             React + Vite web app (DESIGN.md: the screens; BACKEND_NEEDS.md: what it needs from the backend)
├── llm-service/          OpenAI-compatible gateway in front of Gemini (eval/: measured JSON reliability)
├── recommender/          the ranking math (Pecking Order, the engagement model), a pure package; DESIGN.md, PLAN.md
├── synthetic/            simulated users with known tastes, run against the recommender to measure it; W&B tracking
├── pipelines/            Vertex AI pipeline definitions: the recommender's simulate, evaluate and publish
├── crawler/              finds new event listings every two weeks and proposes them as sources
├── e2e/                  Playwright system tests: the whole stack through its API and a browser
├── k8s/                  Kubernetes manifests, one per service, and the GKE deploy script
├── docs/decisions/       numbered decision records (LLM serving, tagging, RAG, Vertex AI, retrieval, engagement signals, reasons)
├── docs/data-versioning.md   which data version each container uses, and how to trace a row to its run
├── docs/monitoring.md    what is logged and monitored, and where to look
├── docs/milestone2/      the Milestone 2 write-up with run logs and the retrieval example
├── docs/milestone3/      the Milestone 3 write-up: training, the pipeline, deployment, monitoring, the API
├── docs/milestone4/      the Milestone 4 design document: UI, architecture, data flow, sequence, API, code organization
├── docs/testing.md       how everything is tested, and how to run each suite
├── assets/logo/          brand assets (mark, wordmark, icon)
├── .github/workflows/    lint (ruff), frontend (ESLint, Vitest, build), backend (Postgres, coverage), e2e (compose + Playwright, image builds), contracts, and each service's tests
├── ruff.toml             the Python lint rules for every service
├── docker-compose.yml    the whole stack for local development
├── CLAUDE.md             project context, conventions, stub-vs-real list
└── README.md             this file
```

Each Python service has a `pyproject.toml` and `uv.lock` (managed with [uv](https://docs.astral.sh/uv/)), a `Dockerfile` that installs from that lock, and a `.env.example` listing the environment variables it reads. The frontend has `package.json` and `package-lock.json`.

## Components

Every component has its own README, and each opens with the same **At a glance** table: what it
is, how to run it, where the code is, configuration, tests, and its container.

| Component | What it is | Container | README | Tests |
|---|---|---|---|---|
| **frontend** | The React website: Discover, Catalog (list and map), Social, Chat, Saved, the quiz, Profile, admin | `frontend/Dockerfile` (nginx), :5173 | [`frontend/README.md`](frontend/README.md) | Vitest (`npm test`) |
| **backend** | The FastAPI API: accounts, the ranked feed, decisions and signals, the assistant, daily picks, friends, admin, notifications (the daily email, WhatsApp); also runs the classify, embed, re-rank, digest and reminder jobs | `backend/Dockerfile`, :8000 (same image for `enricher`, `embedder`, `ranker`, `digest`, `reminders`) | [`backend/README.md`](backend/README.md) | pytest against Postgres |
| **llm-service** | The model gateway: OpenAI-compatible in, Gemini (Vertex AI or AI Studio) out; schemas, retries, cache, stub mode | `llm-service/Dockerfile`, :8001 | [`llm-service/README.md`](llm-service/README.md) | pytest |
| **extractor** | Reads every source (APIs, feeds, pages through the LLM), normalizes, validates, geocodes, posts to the backend | `extractor/Dockerfile` (one-shot) | [`extractor/README.md`](extractor/README.md) | pytest on saved pages |
| **crawler** | Finds new event listings every two weeks and proposes them as sources | `crawler/Dockerfile` (`--profile crawl`) | [`crawler/README.md`](crawler/README.md) | pytest |
| **recommender** | Pecking Order and the engagement model, a pure Python package the backend imports | none (inside the backend image) | [`recommender/README.md`](recommender/README.md) | pytest |
| **synthetic** | Simulated students that measure the ranking; the pipeline's training step | `synthetic/Dockerfile` (Vertex AI) | [`synthetic/README.md`](synthetic/README.md) | pytest + quick simulation |
| **pipelines** | Vertex AI Pipelines: train, gate and publish the engagement model; the extractor pipeline | runs the synthetic and extractor images | [`pipelines/README.md`](pipelines/README.md) | pytest |
| **postgres** | Postgres 17 with pgvector | `pgvector/pgvector:pg17`, :5432 | (schema in `backend/alembic/`) | used by the backend's tests |
| **contracts** | The agreements: event and profile schemas, taxonomy, `openapi.yaml`, fixtures | none | [`contracts/README.md`](contracts/README.md) | `validate_fixtures.py`, Redocly |
| **e2e** | System tests: the whole stack through its API and a browser | none (tests the others) | [`e2e/README.md`](e2e/README.md) | Playwright |
| **k8s** | One manifest per service, CronJobs, the Ingress, `deploy-gke.sh` | the images above, on GKE | [`k8s/README.md`](k8s/README.md) | deployed and checked on GKE (Milestone 3) |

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

**Tests.** `uv run pytest` in `backend/` (against `docker compose up -d postgres`; `--cov` for coverage), `extractor/`, `llm-service/`, `recommender/`, `crawler/`, `synthetic/` and `pipelines/`; `npm test`, `npm run lint` and `npm run coverage` in `frontend/`; `npx playwright test` in `e2e/` against a running stack; `uvx ruff@0.17.6 check .` at the root. The same suites run in CI. Details: [`docs/testing.md`](docs/testing.md).

**Training, the pipeline, deploying and monitoring** are under [Milestone 3](#milestone-3) above.

**Conventions** and the full status list live in [`CLAUDE.md`](CLAUDE.md). Which data version each container uses, and how to trace any stored event back to the run and commit that produced it, is in [`docs/data-versioning.md`](docs/data-versioning.md).

## Roadmap

1. **MVP (done).** Real extractor against seven Harvard sources, auth, feed, RSVPs, tags and the classifier, the admin area.
2. **RAG and the assistant (done).** Events are chunked and embedded after ingest; retrieval is measured on a labelled question set ([`docs/decisions/0005-fts-retrieval.md`](docs/decisions/0005-fts-retrieval.md)). Since 2026-11-18 `POST /ask` is an assistant: a planner call, code that filters and gathers candidates by taste and by retrieval, and a composer call that picks among them ([`docs/decisions/0009-assistant.md`](docs/decisions/0009-assistant.md)).
3. **Recommender (done, measured on synthetic users).** `/feed` is ranked from hearts, RSVPs, passes and reading time, with a reason on every card. Next: real users, so the engagement model's nightly refit has data, and paging over the ranked order.
4. **Deployment and operations (done, Milestone 3).** The engagement model trained and gated in a Vertex AI pipeline and tracked in W&B; the app on GKE; structured request logs; a crawler that proposes new sources every two weeks.
5. **Design and development (done, Milestone 4).** The design document, CI that builds, lints and tests every push, system tests in a real browser, 96% backend coverage, consistent READMEs.
6. **Notifications (built).** The daily picks by email (opt-in, 7:30 AM New York time, with I'll go, Interested and Not for me buttons) and WhatsApp: the assistant as a chatbot and reminders before events you're going to ([`docs/decisions/0010-notifications.md`](docs/decisions/0010-notifications.md), setup in [`docs/notifications-setup.md`](docs/notifications-setup.md)).
7. **Next.** Deploy on merge and scaling (Milestone 5); crawling beyond Harvard, weighted by location and by how often a source fails; a recommender that adapts faster and explains itself more clearly; a cleaner frontend, starting with the filters; splitting the frontend into smaller modules.

---

*AC215, Harvard University*
