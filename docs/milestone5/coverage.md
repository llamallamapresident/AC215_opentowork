# Test coverage, and what is not tested

Milestone 5 asks for at least 70% of lines on the API and backend code, and for the
functions and modules that lack tests to be documented. Both API services are measured and
gated in CI:

| Code | Lines | Covered | CI fails under |
|---|---:|---:|---:|
| Backend: the FastAPI app and everything it runs (`backend/app`) | 6,160 | **95.1%** | 70% (`backend/pyproject.toml`) |
| llm-service: the Gemini gateway API | 629 | **92.8%** | 70% (`llm-service/pyproject.toml`) |
| Frontend (`frontend/src`, not required) | | 78% of statements | not gated |

Measured 2026-12-08 on `daniel/ms5` (584 backend tests, 114 gateway tests). The tables and
lists below are the output of [`backend/dev/coverage_gaps.py`](../../backend/dev/coverage_gaps.py)
on those runs' `coverage.json`; every `backend.yml` and `llm-service.yml` run prints the
same in its summary, so the current state is always one click away under **Actions**.

## Every function no test runs, and why

| Function | What it is | Why no test runs it | How it is checked instead |
|---|---|---|---|
| `digest.main`, `reminders.main`, `rag.main`, `enrich.main` | The command-line entry points: parse the flags, call `run()` (or the module's equivalent), print the summary, choose the exit code | Each is a few lines of argparse around a function the tests call directly with the same arguments (`digest.run`, `reminders.run`, `rag.run`, `enrich.run`) | Run every day by the CronJobs and the compose one-shots, whose summaries are in the logs |
| `tunnel.refresh_public_url` | At the start of the digest and reminder jobs, adopt the quick tunnel's current address for the links | Needs a cloudflared metrics endpoint; the tests cover the address-reading and adopting it underneath (`current_address`, `use_public_url`) | Superseded by the domain (`deploy-gke.sh domain`), which removes the tunnel |
| `tunnel.start_watch.loop` | The background thread that calls `Watch.check` once a minute | An endless loop on a timer; the tests call `Watch.check` itself, step by step, with a fake clock and a fake Meta (`test_tunnel.py`, 12 tests) | As above |
| `whatsapp.graph_client` | Builds the real HTTP client for Meta's Graph API | It exists so tests can replace it: every WhatsApp test swaps in the fake Meta (`test_whatsapp.py`) | `python -m app.whatsapp --check` against Meta; the live run on 2026-12-04/05 |
| `main.lifespan` | Startup: syncs the taxonomy into the tags table, logs the data versions, starts the tunnel watch | The tests' client is not started as a context manager, so the lifespan does not run; `conftest.py` syncs the taxonomy itself, once | Every backend start logs `taxonomy synced` and `data versions` |

## Partly tested modules (under 80%), and why

| Module | Covered | What the tests do not reach |
|---|---:|---|
| `app/tunnel.py` | 75.6% | The thread around `Watch.check` and the one-off refresh above; `Watch.check`'s own branches are 92% covered |

Every other module is at 80% or more; the lines they do not reach are mostly error paths
inside tested functions: a model gateway that times out or is unreachable (`llm.py`, 80.4%:
the paced-call wait and the transport errors, which the tests reach through `LLMError`
but not through each `httpx` exception), and in `rag.py` the one-shot answer that only
`python -m app.rag --ask` uses (branches of `_print_ask` and `generate`); the assistant's
retrieval, which serves real requests, is covered.

## Backend (`backend/app`): the module table, from the report

95.1% of lines overall. Below the table: every function no test runs, and for modules under 80% also the functions only partly run.

| Module | Lines | Covered | Not run |
|---|---:|---:|---:|
| `app/tunnel.py` | 78 | 75.6% | 19 |
| `app/llm.py` | 112 | 80.4% | 22 |
| `app/reminders.py` | 121 | 83.5% | 20 |
| `app/digest.py` | 138 | 85.5% | 20 |
| `app/rag.py` | 241 | 86.7% | 32 |
| `app/enrich.py` | 254 | 89.8% | 26 |
| `app/security.py` | 31 | 90.3% | 3 |
| `app/whatsapp.py` | 525 | 92.4% | 40 |
| `app/chunking.py` | 74 | 93.2% | 5 |
| `app/signals.py` | 99 | 93.9% | 6 |
| `app/emails.py` | 217 | 94.5% | 12 |
| `app/tagging.py` | 100 | 97.0% | 3 |
| `app/assistant.py` | 1498 | 97.3% | 40 |
| `app/keywords.py` | 80 | 97.5% | 2 |
| `app/main.py` | 707 | 97.5% | 18 |
| `app/ranking.py` | 788 | 97.5% | 20 |
| `app/mailer.py` | 106 | 98.1% | 2 |
| `app/notify.py` | 114 | 98.2% | 2 |
| `app/recap.py` | 300 | 98.3% | 5 |
| `app/db.py` | 278 | 98.9% | 3 |
| `app/__init__.py` | 0 | 100.0% | 0 |
| `app/actions.py` | 30 | 100.0% | 0 |
| `app/cursor.py` | 13 | 100.0% | 0 |
| `app/persona.py` | 196 | 100.0% | 0 |
| `app/requestlog.py` | 33 | 100.0% | 0 |
| `app/taxonomy.py` | 27 | 100.0% | 0 |

### `app/tunnel.py` (75.6%)

Never run by a test: `refresh_public_url`, `start_watch.loop`.
Partly run: `start_watch` (44%), `Watch.check` (92%).

### `app/reminders.py` (83.5%)

Never run by a test: `main`.

### `app/digest.py` (85.5%)

Never run by a test: `main`.

### `app/rag.py` (86.7%)

Never run by a test: `main`.

### `app/enrich.py` (89.8%)

Never run by a test: `main`.

### `app/whatsapp.py` (92.4%)

Never run by a test: `graph_client`.

### `app/main.py` (97.5%)

Never run by a test: `lifespan`.

## llm-service: the module table, from the report

92.8% of lines overall. Below the table: every function no test runs, and for modules under 80% also the functions only partly run.

| Module | Lines | Covered | Not run |
|---|---:|---:|---:|
| `schema_tools.py` | 94 | 88.3% | 11 |
| `cache.py` | 57 | 89.5% | 6 |
| `upstream.py` | 156 | 91.0% | 14 |
| `main.py` | 238 | 94.1% | 14 |
| `config.py` | 84 | 100.0% | 0 |

Every function is run by at least one test, and every module is above 80%: the lines not run are branches inside tested functions (error paths, mostly).

## Keeping it current

```bash
cd backend && uv run pytest --cov --cov-report=json:coverage.json
uv run python dev/coverage_gaps.py coverage.json --title "Backend (backend/app)"
cd ../llm-service && uv run pytest --cov --cov-report=json:coverage.json
python3 ../backend/dev/coverage_gaps.py coverage.json --title "llm-service"
```

Raising coverage in this milestone: the real SMTP mailer (`app/mailer.py`, 58% to 98%,
`tests/test_mailer.py` against a stand-in server), the digest's path when one student's
email cannot be built (79% to 86%), and the engagement model's gated retraining, new code
at full coverage (`tests/test_retrain.py`, `recommender/tests/test_engagement.py`).
