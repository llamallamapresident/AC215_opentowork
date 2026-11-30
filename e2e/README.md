# e2e/

**At a glance**

| | |
|---|---|
| **What it is** | System tests: the whole stack driven through its API and a real browser (Playwright) |
| **Run it** | `docker compose up -d --build --wait postgres backend llm-service frontend`, then `npx playwright test` |
| **Code** | `tests/api.spec.js`, `tests/user-flows.spec.js`, `tests/onboarding.spec.js`, `tests/helpers.js`, `playwright.config.js` |
| **Configuration** | `FRONTEND_URL`, `API_URL`, `PW_CHANNEL` |
| **Tests** | This folder is the tests: 14 (4 API, 5 flows × desktop and phone), in [`e2e.yml`](../.github/workflows/e2e.yml) |
| **Container** | None of its own: it tests the others' containers |

System tests: the whole stack started the way a developer starts it (`docker compose up`),
then driven from the outside with [Playwright](https://playwright.dev), through the API and
in a real browser. They are the "system" level of the test plan in
[`docs/testing.md`](../docs/testing.md); unit and integration tests live in each service.

```
docker compose up  ──▶  postgres + backend + llm-service + frontend
                              ▲                        ▲
            tests/api.spec.js (HTTP)        tests/user-flows.spec.js, tests/onboarding.spec.js
                                                (Chromium, desktop + phone)
```

## Running it

```bash
docker compose up -d --build --wait postgres backend llm-service frontend
cd e2e && npm ci && npx playwright install chromium
npx playwright test                    # everything, at desktop and phone sizes
npx playwright test --project=desktop  # one size
npx playwright show-report             # the HTML report, with a trace for any failure
```

Each test posts its own events through the ingest route and makes its own account, with a
word unique to the run, so the tests work against a database that already has data and can
run again and again.

## How it's organized

| File | What it does |
|---|---|
| `tests/api.spec.js` | The API over HTTP: health and the auth guard; ingest → feed → RSVP → plans; the assistant answering with the asked-about event; bad input refused with a 4xx |
| `tests/user-flows.spec.js` | The browser: sign up → skip the quiz → Discover → Catalog search → I'll go → Saved; Chat answering with event cards; a wrong password showing an error |
| `tests/onboarding.spec.js` | The quiz at `/welcome`: answer all four steps, then check the answers in `GET /me/profile`, the account onboarded for good, the feed explaining a card with "You asked for", and `/profile` showing the picks; a reload half-way keeps the answers, and Skip saves what was picked |
| `tests/helpers.js` | Unique words, events posted through ingest, accounts registered through the API |
| `playwright.config.js` | Two projects (Desktop Chrome, Pixel 7), reporters (list, HTML, JUnit), traces on failure |
| `screenshots.mjs` | Not a test: takes the screenshots in `docs/milestone4/screenshots/` (`node screenshots.mjs`, needs Google Chrome) |
| `demo.mjs`, `make-gif.py` | Not tests: capture the main flow as frames, then join them into `docs/milestone4/screenshots/demo.gif` (`uv run --with pillow python make-gif.py demo-frames ../docs/milestone4/screenshots/demo.gif`) |

## Configuration

| Variable | Default | What it is |
|---|---|---|
| `FRONTEND_URL` | `http://localhost:5173` | The website |
| `API_URL` | `http://localhost:8000` | The backend |
| `PW_CHANNEL` | (Playwright's Chromium) | `chrome` uses an installed Google Chrome instead |

Without Google credentials llm-service runs in stub mode and the assistant answers
`no_model` by word match; the tests accept that, but the asked-about event must still be
among the picks.

## Tests

This folder is the tests: 14 in all (4 API tests, 5 browser flows × 2 screen sizes). CI runs
them on every push and pull request in [`e2e.yml`](../.github/workflows/e2e.yml), which
starts the stack with compose, puts the counts in the run summary and uploads the HTML
report, traces and, on a failure, the services' logs.

## Container

None of its own: it tests the containers the other services build.
