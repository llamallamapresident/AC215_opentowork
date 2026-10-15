# crawler/

**Not implemented yet. This folder is a placeholder for the crawler.**

## Job

Discover web pages that list events and emit them as targets for the extractor. For the MVP the extractor reads a fixed list of three sites from `contracts/fixtures/targets.json`; the crawler replaces that fixed list with discovered ones.

## Output format

The crawler emits a JSON array in exactly the format of `contracts/fixtures/targets.json`:

```json
[
  {
    "source_id": "career_center",
    "url": "https://careers.example.edu/events",
    "kind": "html",
    "geo_hint": null,
    "discovered_at": "2026-10-09T12:00:00Z"
  }
]
```

| Field | Meaning |
|---|---|
| `source_id` | Short snake_case name for the source. Stable across runs; events extracted from this target carry the same `source_id`. |
| `url` | Page to fetch. |
| `kind` | How to read the page. `html` for now; `image` and `email` are planned. |
| `geo_hint` | Optional `{lat, lng}` or place name the extractor can use when a page has no address. `null` if unknown. |
| `discovered_at` | ISO 8601 timestamp of when the crawler found or last confirmed the target. |

The full schema is [`contracts/target.schema.json`](../contracts/target.schema.json). It also defines optional extractor hints the crawler may set when it knows them: `parse` (`localist`, `trumba`, `tribe`, `ics`, `jsonld`, `llm`, `auto`), `fetch` (`httpx` / `playwright`), `timezone`, `category` and `name`. Leave them out and the extractor fetches with httpx and detects JSON-LD itself, falling back to the LLM. Platform markers worth detecting while crawling, which make extraction free and exact, are listed in [`extractor/SOURCES.md`](../extractor/SOURCES.md#adding-a-source). The extractor reads any file of targets: `python main.py --targets <file>`.

## Suggested first version

1. Start from a seed list of university domains.
2. Follow links whose text or URL mentions events, calendar, workshops, talks, or careers.
3. Keep pages that contain several date-like strings.
4. Write the result to a file or POST it to the extractor; decide with the team which, and record it in `contracts/`.

Keep the crawler in Python so it can share helpers with `extractor/`. Give it a `Dockerfile` and a `docker-compose.yml` entry like the extractor's when it exists.
