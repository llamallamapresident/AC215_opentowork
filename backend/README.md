# backend/

**At a glance**

| | |
|---|---|
| **What it is** | The FastAPI API: accounts, the ranked feed, decisions and signals, the assistant, daily picks, friends, admin, notifications (the daily email, WhatsApp); also the classify, embed, re-rank, digest and reminder jobs |
| **Run it** | `docker compose up --build` → http://localhost:8000 (docs at `/docs`) · alone: `uv run uvicorn app.main:app --reload` |
| **Code** | `app/main.py` (routes), `app/db.py` (SQL), `app/ranking.py`, `app/assistant.py`, `app/recap.py`, `app/digest.py`, `app/whatsapp.py`, `alembic/versions/` |
| **Configuration** | [`.env.example`](.env.example): `DATABASE_URL`, `JWT_SECRET`, `LLM_BASE_URL`, `FRONTEND_ORIGIN` |
| **Tests** | `uv run pytest` against Postgres, in `yardbird_test` (584 tests) · `uv run pytest --cov` (95%; fails under 70%) |
| **Container** | [`Dockerfile`](Dockerfile), :8000; the same image runs the `enricher`, `embedder`, `ranker`, `digest` and `reminders` jobs |

Yardbird's API: a FastAPI service that owns the database. It takes events from the
extractor, keeps accounts, decisions and signals, ranks each student's feed (Pecking Order),
answers Chat (the assistant), makes the daily picks, sends them by email and runs the
WhatsApp chatbot and reminders, and runs the admin area. Every route
follows [`contracts/openapi.yaml`](../contracts/openapi.yaml). The same image also runs the
batch jobs that classify, embed and re-rank events after each ingest.

```
extractor ──POST /api/v1/events/ingest──▶ backend ◀──REST + JWT── frontend
                                            │  ▲
                              llm-service ◀─┘  └─▶ Postgres + pgvector
                              (Gemini)
```

## Running it

```bash
docker compose up --build                 # the whole stack; the API is at http://localhost:8000
curl localhost:8000/health                # {"status":"ok"}
open http://localhost:8000/docs           # interactive API docs (FastAPI's Swagger UI)
```

On its own, with Postgres from compose:

```bash
docker compose up -d postgres
cd backend && cp .env.example .env && uv sync
uv run alembic upgrade head               # the schema (the container does this at start)
uv run uvicorn app.main:app --reload      # http://localhost:8000
```

The batch jobs (compose one-shots after the extractor; CronJobs on GKE):

```bash
uv run python -m app.enrich               # classify new or changed events into the taxonomy (+ keywords)
uv run python -m app.rag                  # chunk and embed events into pgvector (the RAG index)
uv run python -m app.ranking --offline    # nightly: retrain the engagement model (gated), rebuild taste totals
uv run python -m app.ranking --models     # the engagement model registry: every fit, deployed or rejected
uv run python -m app.ranking --rollback   # put back the previous deployed model
uv run python -m app.tagging --all        # recompute the rule tags (time of day, weekend, ...)
uv run python -m app.digest --dry-run --out /tmp/digests   # render the daily email, send nothing
uv run python -m app.reminders            # WhatsApp reminders due now (only purges without WHATSAPP_*)
uv run python -m app.whatsapp --check     # what Meta still needs; --set-webhook https://<address> re-points the bot
```

Notifications are off until configured; [`docs/notifications-setup.md`](../docs/notifications-setup.md)
is the step-by-step setup (free for a demo: a Gmail sender and Meta's test number).

## How it's organized

| File | What it does |
|---|---|
| `app/main.py` | The routes: validate the request (Pydantic), call a module, shape the response. Thin on purpose |
| `app/db.py` | All SQL for event cards and lists, from shared fragments, so every list agrees on what a card is |
| `app/security.py` | Argon2 password hashes and JWT access tokens |
| `app/ranking.py` | Pecking Order's storage: taste totals kept in step with every write, the ranked feed, each card's reasons and match tier. The math is in [`../recommender`](../recommender) |
| `app/signals.py` | Implicit signals (looks, opens, passes) and which of them count as evidence |
| `app/assistant.py` | `POST /ask` and the daily picks: the planner call, the plan run in code, retrieval and taste channels, the composer call, the guards on every sentence |
| `app/persona.py` | The written profile the assistant reads (`GET /me/taste`) |
| `app/recap.py` | The monthly recap (`GET /me/recap`): the events a user went to in a month or a year, mapped, timed and counted, with a bird, badges, a percentile and next month's goal and picks. No table of its own, no model call |
| `app/rag.py`, `app/chunking.py` | The RAG index: chunks, embeddings, vector and full-text retrieval |
| `app/enrich.py`, `app/keywords.py`, `app/tagging.py`, `app/taxonomy.py` | Classification: rules, the model's taxonomy slugs and keywords, admin overrides |
| `app/llm.py` | The client for llm-service (OpenAI-compatible) |
| `app/requestlog.py` | One structured JSON log line per request (`docs/monitoring.md`) |
| `app/digest.py`, `app/emails.py`, `app/mailer.py` | The daily email: who gets what, the HTML, sending over SMTP |
| `app/whatsapp.py`, `app/reminders.py` | WhatsApp: the webhook, linking a phone, the chatbot (the same assistant as Chat), RSVP reminders |
| `app/notify.py`, `app/actions.py` | Signed email links and the send log; decisions shared by the website, the email and WhatsApp |
| `dev/fake_whatsapp.py` | A pretend phone and Meta API at http://localhost:8003, for trying WhatsApp with no account |
| `dev/seed_recap_demo.py` | A demo student with last month's history (16 events, three friends, nine classmates to be compared with), so the recap has something to show; `--remove` deletes it all |
| `alembic/versions/` | One migration per schema change, applied when the container starts |
| `tests/` | Unit and integration tests (below) |
| `eval/` | Measured quality: the classifier, retrieval (`RETRIEVAL_REPORT.md`) and the assistant's live check |

## Configuration

Environment variables; [`.env.example`](.env.example) lists all of them with their defaults.
Compose sets them itself.

| Variable | Needed | What it is |
|---|---|---|
| `DATABASE_URL` | yes | Postgres with the pgvector extension |
| `JWT_SECRET` | yes | Signs login tokens; the backend refuses to start without one |
| `LLM_BASE_URL` | yes | llm-service's OpenAI-compatible root, with `/v1` |
| `FRONTEND_ORIGIN` | no | The website's origin, for CORS (default `http://localhost:5173`) |
| `ADMIN_EMAILS` | no | Accounts that get the admin role when they sign in |
| `RAG_RETRIEVAL` | no | `vector` (default), `fts` or `hybrid` |
| `ASK_RATE_LIMIT` | no | Questions per user per 10 minutes (default 20) |
| `SMTP_URL`, `SMTP_PASSWORD`, `EMAIL_FROM` | no | Where the daily email goes out (Mailpit in compose); without them it does not send |
| `APP_URL`, `PUBLIC_API_URL` | no | The addresses the email's links point at |
| `WHATSAPP_*` | no | Meta's token, app secret, verify token, number id and number; without them WhatsApp is off |
| `TUNNEL_METRICS_URL`, `TUNNEL_IS_PUBLIC_URL` | no | A quick tunnel's metrics server: the backend follows its address with Meta's webhook (and, on GKE, the links); `app/tunnel.py` |

Without a model (llm-service in stub mode) nothing breaks: classification uses rules only,
the embedder writes nothing, and `/ask` answers by word match with `status: no_model`.

## Tests

```bash
docker compose up -d postgres             # the tests need a real Postgres with pgvector
cd backend && uv sync
uv run pytest                             # 536 tests, in yardbird_test (made and migrated for you)
uv run pytest --cov                       # with coverage of app/ (95%); fails under 70%
uv run pytest tests/test_assistant.py -q  # one area
```

Routes are exercised through FastAPI's `TestClient` against a real database: not the one
`DATABASE_URL` names but its `_test` sibling (`yardbird_test`), which `tests/conftest.py`
creates and migrates, so the accounts and events the tests make never reach the dev data; the LLM gateway
is replaced by a fake that answers by schema name, and email and WhatsApp by a fake mailer and
a fake Graph API, so no model, account or network is needed. Each
test makes its own users and events. CI runs the same suite with coverage
([`backend.yml`](../.github/workflows/backend.yml)); the whole stack is tested from the
outside by [`../e2e`](../e2e). More in [`docs/testing.md`](../docs/testing.md).

## Container

[`Dockerfile`](Dockerfile), built from the repo root (it copies `contracts/` and
`recommender/`): `uv sync --frozen --no-dev`, then at start `alembic upgrade head` and
uvicorn on port 8000. The same image runs the `enricher`, `embedder` and `ranker` one-shots,
the `digest` and `reminders` jobs (compose profile `notify`) and the CronJobs in [`../k8s`](../k8s).

## More

- Decisions behind it: [`docs/decisions/`](../docs/decisions) (0002 tagging, 0003 RAG,
  0006–0008 ranking, 0009 the assistant, 0010 notifications)
- The ranking's design: [`recommender/DESIGN.md`](../recommender/DESIGN.md)
- What the frontend expects: [`frontend/BACKEND_NEEDS.md`](../frontend/BACKEND_NEEDS.md)
