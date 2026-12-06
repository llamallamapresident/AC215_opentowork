# Testing

How Yardbird is tested, what each suite covers, and how to run every one of them on your
machine. CI runs all of it on every push and pull request (`.github/workflows/`).

## The three levels

| Level | What it checks | Where |
|---|---|---|
| **Unit** | One function or component on its own, no network, no database | `recommender/tests` (the ranking math), `frontend/src/*.test.js` (formatters, filters, the deck's, Chat's, the pop-up's and the recap's rules, components in jsdom), `llm-service/tests` (schema tools, the cache), `extractor/tests` (each parser on saved pages), `crawler/tests` (link scoring on saved pages), `synthetic/tests` and `pipelines/tests` |
| **Integration** | Several pieces together, with only the outside world faked | `backend/tests`: every route through FastAPI's `TestClient` against a **real Postgres** (migrations, SQL, ranking totals, the RAG index), with the LLM gateway replaced by a fake that answers by schema name, and email and WhatsApp by a fake mailer and a fake Graph API (`test_digest.py`, `test_email_links.py`, `test_whatsapp.py`, `test_reminders.py`); `test_recap.py` builds recaps from RSVPs, signals and friends it writes itself. `llm-service/tests`: the gateway against a fake Gemini. `extractor/tests`: the whole pipeline (fetch → parse → normalize → validate → post) against fake services. `frontend/src/mock.test.js`: the mock backend checked against `contracts/openapi.yaml`. `contracts/validate_fixtures.py`: every fixture against its schema |
| **System** (end to end) | The whole stack as a developer starts it, through its public interfaces | `e2e/`: Playwright against `docker compose up` (Postgres, backend, llm-service, the nginx-served website). `api.spec.js` drives the HTTP API; `user-flows.spec.js` drives a real browser at desktop and phone sizes: sign up → skip the quiz → Discover → Catalog search → I'll go → Saved; ask Chat a question and get event cards; a wrong password shows an error; `onboarding.spec.js` answers the four-step quiz and follows the answers to `GET /me/profile`, the ranked feed's "You asked for" reason and `/profile`, and checks that a reload mid-quiz keeps the picks. Also `synthetic/`: simulated students using the real ranking code for 30 days, which the CI quick run checks end to end |

## Numbers (2026-12-04, with notifications)

| Suite | Tests | Coverage |
|---|---|---|
| backend (API and backend code) | 536 passed, 1 skipped | **94%** of `backend/app` (CI fails under 50%) |
| frontend (Vitest) | 542 | 78% of statements, 79% of lines in `frontend/src` |
| e2e (Playwright) | 14 (4 API, 5 browser flows × desktop and phone) | — |
| extractor | 150 passed, 2 skipped | — |
| llm-service | 101 | — |
| recommender | 67 | — |
| synthetic | 31 | — |
| crawler | 17 | — |
| pipelines | 8 | — |

The skips are conditional: one backend test needs ingested events in the database, and two
extractor tests need the Playwright browser, which only the extractor's image installs.

## Tools

| Tool | Used for |
|---|---|
| **pytest** + **pytest-cov** | every Python suite; coverage of `backend/app` (`[tool.coverage]` in `backend/pyproject.toml`) |
| FastAPI **TestClient** | the backend's routes in process, against Postgres |
| **Vitest** + **jsdom** + **@vitest/coverage-v8** | the frontend's unit and component tests and their coverage |
| **Playwright** | the system tests, API and browser (`e2e/`) |
| **ruff** | Python lint over every service (`ruff.toml`: pyflakes and pycodestyle's error classes) |
| **ESLint** | frontend lint (`frontend/eslint.config.js`: recommended rules and React's rules of hooks) |
| **Redocly CLI**, **jsonschema** | the OpenAPI contract and the fixtures |

## Running the tests yourself

Every Python service is a uv project: `uv sync` once in its folder, then `uv run pytest`.

```bash
# Backend: needs a Postgres with pgvector (the compose one is fine)
docker compose up -d postgres
cd backend && uv sync
uv run pytest                          # all of it, in yardbird_test (made and migrated for you)
uv run pytest --cov                    # with coverage; fails under 50%
uv run pytest --cov --cov-report=html  # then open htmlcov/index.html

# Frontend
cd frontend && npm ci
npm test                 # Vitest
npm run coverage         # with coverage; coverage/index.html
npm run lint             # ESLint
npm run build            # the production build

# The other Python services: no database, no network, no keys
cd extractor   && uv sync && uv run pytest -q
cd llm-service && uv sync && uv run pytest tests -q
cd recommender && uv sync && uv run pytest -q
cd crawler     && uv sync && uv run pytest -q
cd synthetic   && uv sync && uv run pytest -q     # about 5 minutes: it simulates
cd pipelines   && uv sync && uv run pytest -q

# Contracts and lint
python contracts/validate_fixtures.py
npx --yes @redocly/cli@latest lint contracts/openapi.yaml
uvx ruff@0.17.6 check .                           # from the repo root
```

### System tests

```bash
cd e2e && npm ci && npx playwright install chromium
npm run stack:up                    # a throwaway stack: website :5273, API :8100, its own database
npx playwright test                 # both sizes; add --project=desktop for one
npx playwright show-report          # the HTML report, with a trace for any failure
npm run stack:down                  # stop it and delete its database
```

They post their own events through the ingest route and make their own accounts, so they
run on their own stack (`e2e/compose.e2e.yml`, Compose project `yardbird-e2e`), never the one
you develop against: `e2e/global-setup.js` refuses the dev stack's ports (5173, 8000) and any
address not on this machine (`e2e/stack.js`; `E2E_STACK_IS_DISPOSABLE=1` overrides it).
`FRONTEND_URL` and `API_URL` point them at another address (defaults `http://localhost:5273`
and `http://localhost:8100`); `PW_CHANNEL=chrome` uses an installed Google Chrome instead of
downloading Playwright's Chromium. Without Google credentials llm-service runs in stub mode
and the assistant answers `no_model` (a word match), which the tests accept; with a model the
answer must still include the asked-about event.

## In CI

| Workflow | On every push and pull request |
|---|---|
| `lint.yml` | ruff over every Python service; findings show as annotations on the pull request |
| `backend.yml` | migrations, then the backend tests with coverage against a pgvector Postgres service; the coverage table in the run summary; `htmlcov/`, `coverage.xml` and JUnit results as an artifact; fails under 50% |
| `frontend.yml` | ESLint, Vitest with coverage (table in the run summary, report as an artifact), the production build |
| `e2e.yml` | builds and starts the throwaway stack (`e2e/compose.e2e.yml`), runs the Playwright system tests (counts in the run summary, HTML report and traces as an artifact, service logs on failure); a second job builds every service's image |
| `contracts.yml` | fixtures against their schemas, the OpenAPI lint |
| `extractor.yml`, `llm-service.yml`, `recommender.yml`, `crawler.yml`, `synthetic.yml`, `pipelines.yml` | each service's tests from its lockfile (`synthetic.yml` also runs the quick simulation) |

## Writing a test

- A backend test makes its own users and events (`conftest.py` fixtures) and never assumes
  an empty database. The suite runs in the `_test` sibling of the database `DATABASE_URL`
  names (`yardbird` -> `yardbird_test`), which `conftest.py` creates and migrates, so its
  accounts never reach the dev database. Fake the gateway (`tests/test_assistant.py`'s `gateway` fixture), never
  call a real model.
- A test that depends on the time of day pins it: "today" is New York time, and CI runs at
  every hour.
- A system test finds its data by a word unique to the run (`e2e/tests/helpers.js tag()`),
  and turns off the daily-picks pop-up (`yardbird.popup` = `off`), which would otherwise
  open over the page at a calm moment.
