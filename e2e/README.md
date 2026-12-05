# e2e/

**At a glance**

| | |
|---|---|
| **What it is** | System tests: the whole stack driven through its API and a real browser (Playwright) |
| **Run it** | `npm run stack:up` (a throwaway stack), then `npx playwright test`, then `npm run stack:down` |
| **Code** | `tests/api.spec.js`, `tests/user-flows.spec.js`, `tests/onboarding.spec.js`, `tests/helpers.js`, `playwright.config.js`, `stack.js`, `compose.e2e.yml` |
| **Configuration** | `FRONTEND_URL`, `API_URL`, `PW_CHANNEL` |
| **Tests** | This folder is the tests: 14 (4 API, 5 flows × desktop and phone), in [`e2e.yml`](../.github/workflows/e2e.yml) |
| **Container** | None of its own: it tests the others' containers |

System tests: the whole stack started the way a developer starts it (`docker compose`, as its
own throwaway project), then driven from the outside with [Playwright](https://playwright.dev), through the API and
in a real browser. They are the "system" level of the test plan in
[`docs/testing.md`](../docs/testing.md); unit and integration tests live in each service.

```
npm run stack:up  ──▶  postgres + backend + llm-service + frontend   (project yardbird-e2e)
                              ▲                        ▲
            tests/api.spec.js (HTTP)        tests/user-flows.spec.js, tests/onboarding.spec.js
                                                (Chromium, desktop + phone)
```

## Running it

```bash
cd e2e && npm ci && npx playwright install chromium
npm run stack:up                       # the throwaway stack: http://localhost:5273, API on :8100
npx playwright test                    # everything, at desktop and phone sizes
npx playwright test --project=desktop  # one size
npx playwright show-report             # the HTML report, with a trace for any failure
npm run stack:down                     # stop it and delete its database
```

Each test posts its own events through the ingest route and makes its own account, with a
word unique to the run, so the tests can run again and again on the same stack.

**Never against the dev stack or a deployment.** Those accounts and events would sit in the
database as if they were students (the crowd's tastes and "Popular on campus" count them), so
the tests run on their own stack: [`compose.e2e.yml`](compose.e2e.yml) starts the same services
as a separate Compose project (`yardbird-e2e`) with its own database volume, publishing only
the website on :5273 and the API on :8100, beside a dev stack on :5173 and :8000 if one is up.
Whatever the root `.env` says, it sends no real email or WhatsApp message. Before any test,
[`global-setup.js`](global-setup.js) checks the addresses ([`stack.js`](stack.js)) and refuses
the dev stack's ports and any address not on this machine; the screenshot and demo scripts make
the same check. `E2E_STACK_IS_DISPOSABLE=1` overrides it for a stack you are sure holds nothing
worth keeping.

## How it's organized

| File | What it does |
|---|---|
| `tests/api.spec.js` | The API over HTTP: health and the auth guard; ingest → feed → RSVP → plans; the assistant answering with the asked-about event; bad input refused with a 4xx |
| `tests/user-flows.spec.js` | The browser: sign up → skip the quiz → Discover → Catalog search → I'll go → Saved; Chat answering with event cards; a wrong password showing an error |
| `tests/onboarding.spec.js` | The quiz at `/welcome`: answer all four steps, then check the answers in `GET /me/profile`, the account onboarded for good, the feed explaining a card with "You asked for", and `/profile` showing the picks; a reload half-way keeps the answers, and Skip saves what was picked |
| `tests/helpers.js` | Unique words, events posted through ingest, accounts registered through the API |
| `playwright.config.js` | Two projects (Desktop Chrome, Pixel 7), reporters (list, HTML, JUnit), traces on failure |
| `compose.e2e.yml`, `stack.js`, `global-setup.js` | The throwaway stack, and the check that the tests point at it |
| `screenshots.mjs` | Not a test: takes the screenshots in `docs/milestone4/screenshots/` (`node screenshots.mjs`, needs Google Chrome). On the throwaway stack with real events in it: `docker compose -p yardbird-e2e -f ../docker-compose.yml -f compose.e2e.yml run --rm extractor` first (and `enricher`, `embedder` for Chat) |
| `demo.mjs`, `make-gif.py` | Not tests: capture the main flow as frames, then join them into `docs/milestone4/screenshots/demo.gif` (`uv run --with pillow python make-gif.py demo-frames ../docs/milestone4/screenshots/demo.gif`) |

## Configuration

| Variable | Default | What it is |
|---|---|---|
| `FRONTEND_URL` | `http://localhost:5273` | The website (the throwaway stack's) |
| `API_URL` | `http://localhost:8100` | The backend (the throwaway stack's) |
| `E2E_STACK_IS_DISPOSABLE` | (unset) | `1` lets the tests run against other addresses |
| `PW_CHANNEL` | (Playwright's Chromium) | `chrome` uses an installed Google Chrome instead |

Without Google credentials llm-service runs in stub mode and the assistant answers
`no_model` by word match; the tests accept that, but the asked-about event must still be
among the picks.

## Tests

This folder is the tests: 14 in all (4 API tests, 5 browser flows × 2 screen sizes). CI runs
them on every push and pull request in [`e2e.yml`](../.github/workflows/e2e.yml), which
starts the same throwaway stack, puts the counts in the run summary and uploads the HTML
report, traces and, on a failure, the services' logs.

## Container

None of its own: it tests the containers the other services build.
