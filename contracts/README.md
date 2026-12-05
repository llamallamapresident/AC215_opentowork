# contracts/

**At a glance**

| | |
|---|---|
| **What it is** | The agreements between services: event, target and profile JSON Schemas, the taxonomy, `openapi.yaml`, fixtures |
| **Run it** | Nothing runs; every service reads these files |
| **Code** | `event.schema.json`, `openapi.yaml`, `taxonomy.json`, `profile.schema.json`, `target.schema.json`, `fixtures/` |
| **Configuration** | None |
| **Tests** | `python contracts/validate_fixtures.py` and `npx --yes @redocly/cli@latest lint contracts/openapi.yaml` (both in [`contracts.yml`](../.github/workflows/contracts.yml)) |
| **Container** | None: copied into the backend, extractor and frontend images |

The agreements between services. Every service is built against these files, so a change here is a change to someone else's code. **Discuss changes with the team before making them**, and update every consumer in the same pull request.

| File | What it defines | Who depends on it |
|---|---|---|
| `event.schema.json` | JSON Schema (draft 2020-12) for one normalized event record | extractor (produces), backend (validates on ingest, stores), crawler (indirectly) |
| `openapi.yaml` | OpenAPI 3.1 spec for the whole backend API (version 0.3.0, the 2026-11-18 revamp): the feed and its `EventCard` (with `score`, `match` and `reasons`), plans and friends, the profile and `GET /me/taste`, the assistant's `POST /ask` (its plan with friends and popularity, the relaxation `note`) and the daily picks (`/me/picks`), implicit signals (`POST /signals`), ingest and admin | backend (implements), frontend (`src/api.js` calls it; `src/mock.js` answers every route the same way and is checked by `src/mock.test.js`), extractor (calls ingest) |
| `taxonomy.json` | The fixed tag vocabulary (version 2): categories, their subcategories, and general tags in display groups, including the timing tags (`all-day`, `morning`, `afternoon`, `evening`, `weekend`, `multi-day`) the backend assigns from the clock. Slugs are permanent; descriptions are the classifier's rules | backend (the `tags` table, rule tags, classifier, feed filters, the assistant's planner), frontend (profile pickers, labels, Catalog filters, the mock) |
| `taxonomy.schema.json` | JSON Schema for `taxonomy.json` | `validate_fixtures.py` |
| `fixtures/events.json` | 25 fake university events that match `event.schema.json` | extractor (`--fixtures` posts them), the backend's classifier eval, the frontend's mock (which dresses them as live: real sources, taxonomy tags, dates moved forward) |
| `target.schema.json` | JSON Schema for one target: the crawler's base fields plus optional extractor hints (`parse`, `fetch`, `timezone`, `category`, `name`) and `label`, the short display name users see | crawler (produces), extractor (consumes) |
| `fixtures/targets.json` | The sources the extractor reads (see `extractor/SOURCES.md`), each with its `label`; the format the crawler emits | extractor, crawler, backend (`ranking.source_label`, the assistant's planner), frontend (`format.js sourceLabel`, profile pickers, the mock) |
| `profile.schema.json` | JSON Schema for the stated preferences, the body of `GET`/`PUT /me/profile`: four pick lists (`categories`, `subcategories`, `tags`, `sources`) and their `less_` twins, no free text | backend (validates on PUT; the ranking and the written profile read the picks), frontend (the questionnaire and `/profile`, whose limits come from this file; the mock) |
| `fixtures/profiles.json` | Four example profiles with no free text, using less_ picks and timing tags | backend tests (`test_profile.py`), frontend tests (`mock.test.js`, `profile.test.js`), `validate_fixtures.py` |
| `validate_fixtures.py` | Checks the fixtures against their schemas, profile picks against the taxonomy and targets (no value in a field and its `less_` twin), and the taxonomy against its schema; same script CI runs | everyone, before pushing |

## Checking your changes

```bash
pip install "jsonschema[format-nongpl]"
python contracts/validate_fixtures.py
npx --yes @redocly/cli@latest lint contracts/openapi.yaml
```

CI (`.github/workflows/contracts.yml`) runs both on every push and pull request.

## Conventions

- Timestamps are ISO 8601 strings with an explicit timezone offset (`2026-10-14T11:00:00-04:00` or `...Z`).
- `(source_id, external_id)` identifies an event. Posting the same pair again updates the existing row instead of creating a new one.
- `source_id` values are short snake_case identifiers (`harvard_seas`, `harvard_gazette`) and must match between `targets.json` and the events extracted from that target. The fake events in `fixtures/events.json` keep their placeholder sources (`career_center`, ...); the frontend's mock shows them as `harvard_ocs`, `harvard_seas` and `harvard_gazette`.
- A source's name on screen is its target's `label`, read by the backend and the frontend alike, so the two never name a source differently. Hand-added events (`source_id` `manual`) read as "Yardbird".
- Unknown fields are rejected by the schema (`additionalProperties: false`). Add a field to the schema first, then start producing it.
- `EventCard` in `openapi.yaml` is what the frontend sees. It is a flattened view of an event plus per-user fields (`rsvp_status`, `liked`, `friends_going`, and on the ranked feed `score`, `match` and `reasons`), so it is intentionally not the same shape as `event.schema.json`.
- A few fields are optional in the spec though the backend always sends them: `AskPlan.friends`, `friend_names` and `popular`, and `AskResult.note` (review round 2, 2026-11-18). Chat keeps its conversation in sessionStorage and sends the last plan back, so answers from before them must still read: a missing one means false, empty or null.
- `Signal.surface` says where a signal came from, and that decides whether it is evidence: an `impression` or `dwell` on a list surface (`catalog`, `multiday`, `list`) is logged but never counts toward the user's tastes; `detail`, `link` and `pass` count from any surface. Keep sending them all.
- The length and count limits on the assistant's shapes (`AskPlan`, `AskResult`, `DailyPicks`) describe what the backend returns after its guards. The schemas it sends the model carry none of them: the gateway validates the model's reply against them and would retry on every overlong string.
