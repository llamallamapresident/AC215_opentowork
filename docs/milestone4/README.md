# Milestone 4: Design & Development

Yardbird finds the events on Harvard's calendars, turns each page into a clean record with an
LLM, and shows every student a feed ranked to their tastes, an assistant they can ask in
their own words, and their friends' plans. This milestone is the application design document
and the evidence that the app is deployment-ready: one command starts every service, the
website talks to the API locally, and CI builds, lints and tests every commit.

| Milestone 4 asks for | Where it is |
|---|---|
| App design: UI, architecture, code organization | This document: [user interface](#1-user-interface), [solution architecture](#2-solution-architecture), [technical architecture](#3-technical-architecture), [data flow](#4-data-flow), [sequence](#5-sequence-diagram-asking-chat), [API](#6-api-contract-summary), [code organization](#7-code-organization) |
| APIs and a frontend connected end to end | [`backend/`](../../backend) (FastAPI) and [`frontend/`](../../frontend) (React); [screenshots](#1-user-interface) and the [system tests](../testing.md#system-tests) that drive them together |
| Containerized, one command, documented local URLs | [Running it locally](#8-running-it-locally) |
| CI: build, lint, tests on every push and pull request | [`.github/workflows/`](../../.github/workflows), summarized in [CI](#9-continuous-integration) |
| Unit, integration and system tests; coverage of at least 50% | [`docs/testing.md`](../testing.md): backend coverage **96%**, enforced in CI |
| Test documentation | [`docs/testing.md`](../testing.md) |

---

## 1. User interface

### From wireframe to app

Milestone 1's mockup ([`docs/milestone2/design/milestone1-mockup.png`](../milestone2/design/milestone1-mockup.png))
was two phone screens: pick a few interests, then a list feed of the day's events:

![Milestone 1 mockup: an interest picker and a list feed](../milestone2/design/milestone1-mockup.png)

The screen-by-screen design that
followed, with every state and field, is [`frontend/DESIGN.md`](../../frontend/DESIGN.md).
The app grew into five destinations, the same on every screen size (a top bar on desktop, a
tab bar on phones):

| Destination | What a student does there |
|---|---|
| **Discover** `/` | One event at a time, in their ranked order: ♥ to save, ✕ to pass, ⓘ for details. A short line says why each card is there; a tap shows the full breakdown |
| **Catalog** `/catalog` | Every upcoming event as a list or a map, with search and filters (date, type, time of day, format, free food, school) |
| **Social** `/social` | What friends are going to; find people and accept requests |
| **Chat** `/chat` | Ask in their own words ("free food tonight?", "AI talks this week") and get events picked from the feed, each with a reason |
| **Saved** `/saved` | Their own plans: Going, Maybe and hearted events by day |

Plus a four-step quiz for new accounts (`/welcome`), the profile (`/profile`: what the
assistant knows about them and their picks), a daily pop-up of up to three picks, and an
admin area (`/manage`).

### Screens

The real frontend calling the real API, on the local compose stack (`docker compose up`, with
Gemini on Vertex AI behind the gateway); the [system tests](../testing.md#system-tests) drive
these same flows on every push.

**Demo** (sign up → the quiz → Discover and its "why" → an event in Catalog → I'll go → Saved →
a question answered in Chat; made by `e2e/demo.mjs`):

![Demo of the main flow](screenshots/demo.gif)

| | |
|---|---|
| ![Discover](screenshots/discover.png) **Discover**: the deck, with the reason under the tags | ![Why](screenshots/why.png) **Why this is recommended**: the score split into its parts |
| ![Catalog](screenshots/catalog.png) **Catalog**: search, filters and the list | ![Map](screenshots/map.png) **Catalog's map** |
| ![Event](screenshots/event.png) **An event's panel**: I'll go, Maybe, the heart | ![Chat](screenshots/chat.png) **Chat**: Gemini's answer, the filters it used as chips, and event cards with a reason each |
| ![Saved](screenshots/saved.png) **Saved**: the student's own plans | ![Quiz](screenshots/welcome.png) **The quiz** for a new account |
| ![Phone](screenshots/phone-discover.png) **Phone**: Discover with the tab bar | ![Phone chat](screenshots/phone-chat.png) **Phone**: Chat |

### Primary user flows

1. **First visit.** Create an account (email, username, password) → the quiz asks what
   they're into, when they're free, what to skip and whose events they want → Discover. Skip
   is always there; the feed then starts from what's popular.
2. **Deciding.** On Discover, ♥ saves an event (and offers I'll go), ✕ passes, ⓘ opens the
   details. Every decision, and how long they looked, is a signal: the next cards re-rank
   within seconds.
3. **Browsing.** In Catalog, search or filter, switch to the map, open an event, press
   I'll go or Maybe. The same decision shows on every other screen at once.
4. **Asking.** In Chat, type a question. The answer shows the filters it used as chips
   (remove one to ask again without it), up to a handful of picks with a sentence each, and
   "More for you". With no model available it still answers, from a word match.
5. **Planning.** Saved lists their plans by day; Social shows which friends are going where.

Every list has a loading state (skeletons), an empty state that says what to do next, and an
error state with Retry; Chat says when the AI is offline and answers anyway.

---

## 2. Solution architecture

Six services, each in its own container, plus scheduled jobs. Every LLM call goes through one
gateway, the only place that holds Google credentials.

```mermaid
flowchart LR
  subgraph Sources
    S[Harvard calendars<br/>APIs, feeds, pages]
  end
  subgraph Batch["Batch jobs (compose one-shots, k8s CronJobs)"]
    X[extractor<br/>scrape + LLM extraction]
    EN[enricher<br/>classifier]
    EM[embedder<br/>RAG index]
    R[ranker<br/>nightly refit]
    C[crawler<br/>finds new sources]
  end
  subgraph Online
    FE[frontend<br/>React + nginx]
    BE[backend<br/>FastAPI]
    LLM[llm-service<br/>OpenAI-compatible gateway]
    DB[(Postgres<br/>+ pgvector)]
  end
  G[Gemini on Vertex AI]

  S --> X
  C -. proposals PR .-> X
  X -- POST /api/v1/events/ingest --> BE
  BE <--> DB
  EN --> DB
  EM --> DB
  R --> DB
  X --> LLM
  EN --> LLM
  EM --> LLM
  BE --> LLM
  LLM --> G
  FE -- REST + JWT --> BE
```

| Component | Responsibility |
|---|---|
| **frontend** | The website. Calls the backend's REST API with a bearer token; no business logic beyond display rules |
| **backend** | Accounts, the ranked feed (Pecking Order), decisions and signals, the assistant (`POST /ask`), daily picks, friends, admin. The only service that touches the database at request time |
| **llm-service** | OpenAI-compatible `POST /v1/chat/completions` and `/v1/embeddings` in, Gemini out. Enforces each caller's JSON schema, owns retries and pacing, caches replies locally, falls back to stub mode without credentials |
| **Postgres + pgvector** | Events, users, decisions, signals, tags, taste totals, the chunk embeddings (HNSW index) |
| **extractor** | Reads every source the best way it can (Localist, Trumba, Tribe, ICS, JSON-LD, else page text through the LLM), normalizes, validates against the schema, dedupes, geocodes, posts |
| **enricher / embedder / ranker** | After each ingest: classify events into the taxonomy, chunk and embed them, refit the engagement model and rebuild taste totals |
| **crawler** | Every two weeks, finds new event listings and opens a pull request of proposed sources |
| **pipelines** (Milestone 3) | Vertex AI Pipelines: train and gate the engagement model on simulated students, tracked in W&B |

---

## 3. Technical architecture

| Layer | Technologies | Why |
|---|---|---|
| Frontend | **React 19**, **Vite 7**, React Router 7 (data router, View Transitions), Leaflet (maps), plain CSS with design tokens; served by **nginx** in its container | A static build any host can serve; one origin with the API behind the Ingress |
| Backend | **Python 3.12**, **FastAPI**, Pydantic, **psycopg 3** (SQL, no ORM), **Alembic** migrations, Argon2 password hashes, **JWT** bearer tokens, jsonschema (ingest validation), gzip, one structured JSON log line per request | Typed request/response models straight from the OpenAPI contract; SQL kept in one module |
| Data | **Postgres 17** with **pgvector** (768-dimension embeddings, HNSW cosine index) and a generated full-text `tsvector` | One database for records, rankings and retrieval |
| Models | **Gemini 3.5 Flash-Lite** (chat) and **gemini-embedding-2** (768-d) on **Vertex AI**, behind our own **gateway** | Switching provider is a URL change; credentials in one place |
| Recommender | `recommender/`, a pure Python package (Pecking Order scoring, the engagement logistic model); `synthetic/` simulation; **Vertex AI Pipelines** (Kubeflow) and **Weights & Biases** | The ranking math is testable without a database; trained and gated offline |
| Ingestion | **httpx**, **Playwright** (pages that need a browser), parsers per platform, OpenStreetMap/Google geocoding | Structured data first, the LLM only for pages without it |
| Packaging and runtime | **Docker**, **docker compose** (local), **Kubernetes on GKE Autopilot** (Deployments, CronJobs, one Ingress), Artifact Registry | The same images locally and in the cluster |
| Quality | **GitHub Actions**, pytest + pytest-cov, Vitest, Playwright, ruff, ESLint, Redocly | Every commit built, linted and tested |
| Python tooling | **uv** projects with lockfiles in every service | The same versions on laptops, CI and images |

### Design patterns

- **Contract first.** `contracts/` holds the agreements between teammates and services: the
  event JSON Schema, the taxonomy, the profile schema and `openapi.yaml`. The backend follows
  the spec's paths exactly; the frontend's mock backend is tested against it, so the website
  can be built before an endpoint exists.
- **Gateway.** Every model call is OpenAI-shaped and goes through `llm-service`, which owns
  retries, schemas and credentials. Callers treat a 502 as final.
- **Plan, then execute.** The assistant's first model call returns a plan constrained to
  enums (categories, sources, time windows); code validates it and runs it over the student's
  feed (never model-written SQL). A second call may only pick candidates by handle (E1..En),
  and code checks every sentence it writes against the facts.
- **Graceful degradation.** Without a model, the classifier runs on rules, the assistant
  answers by word match (`status: no_model`), and the pop-up shows the ranking's top: the app
  never shows a 502.
- **One SQL module.** Every event card comes from `app/db.py`'s shared fragments, so every
  list agrees on what a card is; ranking totals are a cache updated in the same transaction
  as the write.
- **Batch jobs as one-shots.** Extraction, classification, embedding and the nightly refit
  are separate containers run after one another locally and as CronJobs in the cluster.
- **One event bus in the browser.** A decision made anywhere is published once and applied to
  every list on screen and in memory, so all five destinations stay in step.

---

## 4. Data flow

From a page on a Harvard site to a card on a student's screen, and back as a signal.

```mermaid
flowchart TB
  subgraph Ingestion
    A1[Source pages, APIs, ICS feeds] --> A2[extractor: fetch<br/>httpx / Playwright]
    A2 --> A3[parse: platform parsers,<br/>or Gemini for messy pages]
    A3 --> A4[normalize: time zones, places,<br/>dedupe, geocode]
    A4 --> A5[validate against<br/>event.schema.json]
  end
  A5 -- POST /api/v1/events/ingest --> B1[(events + rule tags)]
  subgraph Preprocessing["Preprocessing (after each ingest)"]
    B1 --> C1[enricher: Gemini classifies<br/>into the taxonomy + keywords]
    C1 --> C2[embedder: ~1000-char chunks<br/>→ 768-d embeddings → pgvector]
  end
  subgraph Model["Models and inference"]
    D1[Pecking Order: taste scores,<br/>clock, neighbours, friends]
    D2[assistant: planner → filter →<br/>retrieval + taste → composer]
    D3[ranker, nightly: refit the engagement<br/>model, rebuild totals]
  end
  C2 --> D2
  C1 --> D1
  subgraph API["API (FastAPI)"]
    E1[GET /feed] 
    E2[POST /ask]
    E3[GET /me/picks]
  end
  D1 --> E1
  D1 --> E3
  D2 --> E2
  E1 --> F1[frontend: Discover, Catalog]
  E2 --> F2[frontend: Chat]
  E3 --> F3[frontend: daily pop-up]
  F1 -- decisions + implicit signals --> G1[(rsvps, interactions,<br/>signals)]
  F2 -- decisions --> G1
  G1 --> D3
  D3 --> D1
```

---

## 5. Sequence diagram: asking Chat

A student types "any AI talks this week?" on `/chat`.

```mermaid
sequenceDiagram
  actor U as Student
  participant FE as frontend (Chat)
  participant BE as backend /ask
  participant DB as Postgres + pgvector
  participant GW as llm-service
  participant GM as Gemini (Vertex AI)

  U->>FE: types a question, presses Send
  FE->>FE: shows the question and a loading answer
  FE->>BE: POST /ask {question, history, previous_plan} + JWT
  BE->>DB: the student's feed, profile and tastes
  BE->>GW: chat/completions (planner, schema AskPlanDraft)
  GW->>GM: generateContent with the response schema
  GM-->>GW: plan JSON
  GW-->>BE: plan, validated against the schema
  BE->>BE: check the plan's enums, filter the feed, relax if fewer than 3 fit
  BE->>GW: embeddings (the question)
  GW-->>BE: 768-d vector
  BE->>DB: cosine search over the filtered events' chunks
  BE->>BE: taste channel (Pecking Order) + question channel → candidates E1..En
  BE->>GW: chat/completions (composer, schema AskAnswer)
  GW->>GM: generateContent
  GM-->>GW: picks by handle + one sentence each
  GW-->>BE: answer JSON
  BE->>BE: guard every sentence (dates, friends, claims), build AskResult
  BE-->>FE: 200 AskResult {status, answer, picks, plan, more, follow_ups}
  FE-->>U: plan chips, event cards with reasons, "More for you"
  Note over BE,GW: No model (stub, timeout, 502): word match instead,<br/>status "no_model", still 200
```

---

## 6. API contract summary

The full contract is [`contracts/openapi.yaml`](../../contracts/openapi.yaml): **42 operations on
33 paths**, linted on every push. Every route but `/health`, `/auth/*` and ingest needs
`Authorization: Bearer <token>`. Interactive docs: http://localhost:8000/docs.

| Method and path | Request | Response |
|---|---|---|
| `GET /health` | — | `{status: "ok"}` |
| `POST /auth/register` | `{email, username, password}` | `{token}` (201); 409 if taken, 422 if invalid |
| `POST /auth/login` | `{email, password}` | `{token}`; 401 if wrong |
| `GET /me`, `PATCH /me` | — / `{username}` | `User {id, email, username, role, onboarded, incoming_requests}` |
| `GET /feed` | `?sort=recommended\|soonest&category=&subcategory=&tag=&limit=&cursor=` | `FeedPage {events: EventCard[], next_cursor, personalized}`; each card has `reasons`, `score`, `match` when ranked |
| `POST /events/{id}/interaction` | `{action: like\|dislike\|skip}` | 204 |
| `POST`, `DELETE /events/{id}/rsvp` | `{status: going\|interested}` | 204 |
| `POST /signals` | `{signals: [{event_id, kind, surface, ms?, position?}]}` (1–200) | 204 |
| `GET /me/rsvps`, `GET /me/plans` | — | `{events: EventCard[]}` |
| `GET`, `PUT /me/profile` | `Profile` (pick lists and their `less_` twins) | `Profile`; 422 names the bad pick |
| `GET /me/taste` | — | `TasteProfile`: the written profile the assistant reads, the strongest likes and passes, the crowd's favourites |
| `GET`, `POST /me/picks`; `POST /me/picks/seen` | — | `DailyPicks {status, mode, picks: [{event, why}], refreshes_left, for_day}` |
| `POST /ask` | `{question, history?, previous_plan?, replan?}` | `AskResult {status, answer, picks: [{event, why, via}], plan, more, follow_ups, note}`; 429 past 20 in 10 minutes |
| `GET /users/search`, `GET /friends`, `GET /friends/requests`, `GET /friends/plans` | `?q=` | users, requests, `{events: EventCard[]}` |
| `POST`, `DELETE /friends/{username}` | — | 204; 409 if already asked or friends |
| `GET /tags` | — | the taxonomy with counts |
| `/admin/*` (15 operations) | events, overrides, tags, keywords, sources, users | 403 for a non-admin |
| `POST /api/v1/events/ingest` | `Event[]` (event.schema.json) | `{inserted, updated}`; 422 rejects the whole batch. Internal only: not routed by the Ingress |

Try it against the local stack (each line checked on 2026-11-28; without Google credentials `/ask`
and `/me/picks` still answer, with `status: no_model` and `mode: fallback`):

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

---

## 7. Code organization

Frontend, backend and data science live in separate top-level folders, each its own project
with its own dependencies, tests, Dockerfile and CI workflow. They meet only through
`contracts/`.

```
contracts/       the agreements: event + profile JSON Schemas, taxonomy, openapi.yaml, fixtures
frontend/        React app                         → user interface
  src/pages/       one file per destination (Discover, Catalog, Social, Chat, Saved, Profile, admin/)
  src/components/  shared UI (EventPanel, EventArt, Modal, catalog/, chat/)
  src/*.js         display rules as plain functions (format, filters, chat, picks), each with tests
  src/api.js       the only place that calls the backend; src/mock.js the contract-checked mock
backend/         FastAPI app                       → API and application logic
  app/main.py      routes (thin: validate, call a module, shape the response)
  app/db.py        all SQL for cards and lists
  app/ranking.py   Pecking Order's storage and the ranked feed
  app/assistant.py the assistant and daily picks
  app/enrich.py, rag.py, chunking.py, tagging.py   the batch jobs' logic
  alembic/         one migration per schema change
  tests/           integration tests against Postgres
llm-service/     the model gateway                 → model serving
recommender/     Pecking Order and the engagement model, pure Python  → data science
synthetic/       simulated students for evaluation and training        → data science
pipelines/       Vertex AI Pipelines (training, gating, publishing)    → data science / MLOps
extractor/       scraping and LLM extraction       → data ingestion
crawler/         source discovery                  → data ingestion
e2e/             Playwright system tests across the whole stack
k8s/             one manifest per service, CronJobs, Ingress, deploy-gke.sh
docs/            decisions/, milestone write-ups, testing.md, monitoring.md, data-versioning.md
```

Every component folder has a README that opens with the same **At a glance** table (what it is, run it, code, configuration, tests, container), indexed in the root README's [Components](../../README.md#components) table.

Conventions that keep it maintainable: config only from environment variables (each service
has a `.env.example`), schema changes only as migrations, contract changes only with every
consumer updated in the same pull request, decisions recorded in `docs/decisions/` (0001 to
0009).

---

## 8. Running it locally

```bash
git clone https://github.com/llamallamapresident/AC215_opentowork.git && cd AC215_opentowork
docker compose up --build
```

That is the whole setup: no `.env` and no keys are needed. Compose starts Postgres, runs the
migrations, starts the backend, the gateway and the website, then runs the extractor, the
classifier, the embedder and the ranker once, in order.

| What | Where |
|---|---|
| Website | **http://localhost:5173** |
| API | **http://localhost:8000** (`curl localhost:8000/health`) |
| LLM gateway | http://localhost:8001 |
| Postgres | localhost:5432 (user, password and database `yardbird`) |

Without Google credentials the gateway runs in **stub mode**: events from structured sources
still load, classification uses rules, and Chat answers by word match with "AI is offline".
For real model answers, run `gcloud auth application-default login` once (Vertex AI on the
course project), or put an AI Studio key in `.env` (`cp .env.example .env`).

---

## 9. Continuous integration

Every push and pull request runs (details in [`docs/testing.md`](../testing.md#in-ci)):

| Workflow | Build | Lint | Tests |
|---|---|---|---|
| `lint.yml` | | ruff over all Python | |
| `backend.yml` | `uv sync --frozen`, migrations | | unit + integration against Postgres, **coverage ≥ 50% enforced** (96%), report in the run summary and as an artifact |
| `frontend.yml` | `vite build` | ESLint | Vitest with coverage (77%), report in the run summary and as an artifact |
| `e2e.yml` | every Docker image; the stack with compose | | Playwright system tests (API + browser, desktop and phone), HTML report and traces |
| `contracts.yml` | | Redocly lint of `openapi.yaml` | fixtures against their schemas |
| `extractor.yml`, `llm-service.yml`, `recommender.yml`, `crawler.yml`, `synthetic.yml`, `pipelines.yml` | `uv sync --frozen` | | each service's tests |

Continuous deployment (deploy on merge) is Milestone 5; today the cluster is deployed with
`k8s/deploy-gke.sh` (Milestone 3).
