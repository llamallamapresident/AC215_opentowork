# contracts/

The agreements between services. Every service is built against these files, so a change here is a change to someone else's code. **Discuss changes with the team before making them**, and update every consumer in the same pull request.

| File | What it defines | Who depends on it |
|---|---|---|
| `event.schema.json` | JSON Schema (draft 2020-12) for one normalized event record | extractor (produces), backend (validates on ingest, stores), crawler (indirectly) |
| `openapi.yaml` | OpenAPI 3.1 spec for the whole backend API, including endpoints that are not implemented yet | backend (implements), frontend (consumes), extractor (calls ingest) |
| `fixtures/events.json` | 25 fake university events that match `event.schema.json` | extractor (`--fixtures` posts them), the backend's classifier eval, the frontend's mock |
| `target.schema.json` | JSON Schema for one target: the crawler's base fields plus optional extractor hints (`parse`, `fetch`, `timezone`, `category`, `name`) | crawler (produces), extractor (consumes) |
| `fixtures/targets.json` | The sources the extractor reads (see `extractor/SOURCES.md`); the format the crawler emits | extractor, crawler |
| `validate_fixtures.py` | Checks the fixtures against the schema; same script CI runs | everyone, before pushing |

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
- `source_id` values are short snake_case identifiers (`harvard_seas`, `harvard_gazette`) and must match between `targets.json` and the events extracted from that target. The fake events in `fixtures/events.json` keep their placeholder sources (`career_center`, ...).
- Unknown fields are rejected by the schema (`additionalProperties: false`). Add a field to the schema first, then start producing it.
- `EventCard` in `openapi.yaml` is what the frontend sees. It is a flattened view of an event plus per-user fields (`rsvp_status`), so it is intentionally not the same shape as `event.schema.json`.
