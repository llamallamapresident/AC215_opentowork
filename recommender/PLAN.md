# Recommender build plan

Decided 2026-10-29: two recommenders, not one. `DESIGN.md` is the math of the second;
this file is the order of work for both. Nothing here is built yet.

*2026-11-18: both were built, and Scout is retired. The assistant
(`backend/app/assistant.py`, `docs/decisions/0009-assistant.md`) replaced Scout and the
old `/ask`: Chat, and a daily pop-up of up to three picks, each choosing among Pecking
Order's top events and the question's retrieval. The profile is picks only (below), and
Pecking Order reads it at request time (`docs/decisions/0008-revamp.md`). The Scout
sections are kept as the plan as it stood.*

| | **Scout** | **Pecking Order** |
|---|---|---|
| What it does | Reads the profile the user wrote, picks a handful of upcoming events and says why each fits | Orders the whole feed from the user's going / interested / not-for-me history |
| Driven by | One LLM call over the next month of events | Tag arithmetic; no model call |
| Where the user sees it | Its own page: a button, then N cards each with a one-line reason | The default "For you" order on Discover |
| Runs | In the backend at request time, like `/ask` | In the backend inside `/feed`; a pure package does the math |
| Needs the model | Yes. 503 in stub mode, like `/ask` | No. Works with the gateway off |
| Needs history | No. Works from a paragraph on day one | Yes. With none it is soonest-first, which is today's feed |
| New endpoints | `GET /me/profile`, `PUT /me/profile`, `POST /me/picks` | `GET /feed?sort=` (optional) |

Why two: Scout is explainable and useful to a brand-new user, but costs a model call and
can only look at a few events at a time. Pecking Order needs history but costs nothing per
request and ranks everything. They share only the database, so they can be built in
either order and demoed separately.

## Names

- **Scout.** A scout goes out and comes back with a few finds. The word appears in the
  UI: the page is `/scout`, the button says "Scout", the result is "Scout's picks".
- **Pecking Order.** The ranking every flock has. Internal: the UI keeps calling the view
  "For you", and the name lives in code and docs.
- In code: `recommender/` stays the pure package from `DESIGN.md`, with the math in
  `recommender/pecking.py`. The backend gets two adapters, `app/ranking.py` (reads rows,
  calls the package, sorts, keeps the totals) and `app/scout.py` (modelled line for line
  on `app/rag.py`).

## What already exists that both lean on

- `app/rag.py`: embed, retrieve, one schema-constrained chat call, drop any id the model
  names that it was not shown, return cards. Scout is this flow with the profile in place
  of the question and N picks in place of one answer.
- The flat tag bag per event. The feed already assembles `keywords_json` (the
  classifier's open keywords, `event_keywords`) and `tags_json` (taxonomy slugs from
  `event_effective_tags`, admin overrides applied) for every row. Pecking Order's
  vocabulary is the flat set from `DESIGN.md`: keyword slugs, and the taxonomy slugs
  poured into the same bag. The design said the pouring could come later; the reason to
  do it in v1 is that keywords are empty while llm-service is in stub mode, and the rule
  tags are all an event has then. Austin's call.
- `interactions` (like / dislike / skip) and `rsvps` (going / interested), both with
  timestamps: the history. Nothing changes about how they are written.
- `event_chunks` with its HNSW index: Scout's narrowing step once the candidate set
  outgrows one prompt.
- Discover's default view is already labelled "For you" (`SortToggle`, `Discover.jsx`),
  and the frontend never re-sorts events (`filters.js` filters and counts tags, nothing
  more). The backend's order is what the user sees, today.
- Every new route sits under `/me`, which `k8s/60-ingress.yaml` already routes. Neither
  system needs a Kubernetes change until Pecking Order's nightly tag refresh (phase 4).

## Scout

### The profile

*2026-11-18: the profile is picks only (`contracts/profile.schema.json` v2): categories,
subcategories, general tags and sources, each with a `less_` twin. The model reads the
written profile built from the picks and the user's tastes (`backend/app/persona.py`),
never text a user typed. The free-text fields below were removed; migration 0021 strips
them from stored profiles.*

A fixed form, stored as JSON so the frontend can render fields and the backend can
render text. `contracts/profile.schema.json`, every field optional:

```json
{
  "about":        "Second-year CS master's student, new to Boston.",
  "interests":    ["jazz", "ML research talks", "startup pitch nights"],
  "looking_for":  "Meet people outside SEAS. Free dinners are a plus.",
  "avoid":        ["early mornings", "events that need registration weeks ahead"],
  "availability": "Weekday evenings after 6, most weekends."
}
```

Limits in the schema: `about`, `looking_for` 300 characters, `availability` 200, the
two lists at most 10 items of 60 characters. About 1,500 characters in all. It is user
text that goes into a prompt, so it is capped, and the model's output is constrained to
ids from a list we built plus one sentence shown only to the same user, so the worst an
injected instruction can do is produce odd picks for its author.

Table `user_profiles (user_id PK references users, profile JSONB, updated_at)`, one
migration. `GET /me/profile` returns `{}` when none is saved; `PUT /me/profile`
validates against the schema and upserts.

### The call

`POST /me/picks {"count": 5}` (1 to 10, default 5) returns

```json
{"picks": [{"event": <EventCard>, "reason": "A free jazz set on a weekday evening, which you asked for."}],
 "requested": 5, "candidates": 312, "generated_at": "2026-10-29T18:04:00-04:00"}
```

1. **Candidates.** Upcoming, visible events in the next `SCOUT_WINDOW_DAYS` (30), minus
   anything the user has disliked or is already going to. Each becomes one line:
   `#1234 | Tue Nov 4, 6:00 PM | Science Center B | arts: music, free, evening | first 160 chars of the description`.
   The tags come from the effective-tags view, the time from the local zone.
2. **Prompt.** System: who Scout is and the rules (only listed ids, never invent, one
   sentence per pick written to the user, name the profile detail it matches). User:
   today's date, the profile as a Markdown block, the candidate lines, the count.
3. **Schema.** `{"picks": [{"event_id": int, "reason": str}]}`. No `minItems`: the
   gateway validates the reply against our schema and a model that found only three good
   fits must not fail the call.
4. **Guards, in code.** Drop ids not among the candidates, drop duplicates, cut to
   `count`, trim reasons to 200 characters. Fewer than `count` survivors is a valid answer
   and the page says so. Log tokens and latency on every call.
5. **Stub mode.** `llm.gateway_mode()` says stub: answer 503 with the same body `/ask`
   uses, and the page explains Scout needs the model.
6. **Empty profile.** 422 with a message; the frontend sends the user to the form.

### How Scout searches

Phase A, the simple thing: read everything in the window. A compacted line is 60 to 90
tokens, so 400 events are about 30k tokens, which the chat model's context takes
without trouble. Cost at the published price is about a cent per call. On the free tier
the binding limit is tokens per minute, roughly 6 to 8 Scout calls a minute, and 500
calls a day. Fine for the class and the demo, and the number to quote if asked.

Phase B, when `candidates > SCOUT_MAX_CANDIDATES` (400): embed the profile text through
the gateway and keep the nearest events via `rag.retrieve` with `top_events` set to the
cap, then proceed as above. Retrieval decides what the model sees; the model still
decides what to pick. This is the same embedding model and index the Ask page uses, so
it costs one table scan and no new infrastructure. Phase A is the default because its
recall is total and its cost is measured, not guessed.

Later, not now: feed Pecking Order's top liked and disliked tags into the prompt as a
"from their activity" block, so a thin profile still gets informed picks.

### Frontend (Austin)

- `/profile`: the five fields as a form, saved with `PUT /me/profile`. Linked from the
  account menu and from Scout when the profile is empty.
- `/scout`: a count picker (3 / 5 / 10), the Scout button, a loading state (the call takes
  a few seconds), then `EventTile`s with the reason under each. The existing `?event=`
  panel opens on click, so nothing new is needed for details. A page rather than a popup:
  the panel is already the overlay, and a modal under a modal fights the view transitions.
- `api.js` gains `getProfile`, `putProfile`, `scoutPicks`; `mock.js` keeps a profile in
  localStorage and picks fixture events by matching interest words against tags, so the
  page works with `VITE_USE_MOCK=true` and in the Vitest suite.
- Path check: `/scout` and `/profile` are frontend routes and collide with no backend
  prefix, because the backend routes sit under `/me`.

### Tests and eval

- `backend/tests/test_scout.py` with the gateway mocked, like `test_rag.py`: candidate
  compaction, the window and exclusions, every guard (unlisted id dropped, duplicates,
  cut to count), 503 in stub mode, 422 on an empty profile.
- `backend/eval/scout/`: five hand-written profiles. Run against the fixtures and against
  a real snapshot. Record for each: candidates, tokens, latency, picks, and a 1 to 3
  relevance score from a human. Commit the report, as the classifier eval does.

## Pecking Order

### Signals, changed from DESIGN.md

Three outcomes, not four. `going` +2, `interested` +1 (an RSVP of interested, or the
"I'm interested" heart), `disliked` −2. The latest action per (user, event) wins across
both tables. No impressions and no "ignored" outcome for now, because logging what was
rendered is a frontend and contract change of its own. The known cost, from the design:
tastes bias upward, since only acted-on events are seen. v4 adds it back.

### v1: the math, no model

- Per-user centre-and-scale over the user's own outcomes, so the habitual disliker is
  not read as hating everything.
- A shrunken mean per tag: the first click moves a taste a little, each later one less.
- Event score: p-norm (p = 2) over its tags' tastes, positives and negatives kept apart,
  so one strong tag beats many lukewarm ones. Near-zero tastes are dropped.
- Similarity matrix is the identity: no discount, no neighbour prior. `DESIGN.md`
  already says this is where it starts.
- Ninety-day half-life on every signal.
- Stored running totals, as decided 2026-10-18: per user the decayed count, sum and sum
  of squares of raw signals (for the centre and scale), per user-tag the decayed count
  and sum, each row carrying the timestamp it was last decayed to. An interaction or
  RSVP write updates a handful of rows; a feed request reads the user's rows and scores.
  Table `user_tag_stats` plus a small `user_stats`, one migration. The totals are a
  cache: `python -m app.ranking --rebuild [--user N]` recomputes them from the history
  tables, which is also how existing history gets in on day one, and the design's own
  test is that a rebuild equals the incremental result.
- Sort key `(score desc, start_time asc, id)`. A new user has every score at zero and
  gets soonest-first, which is exactly the feed today.

Package `recommender/pecking.py`, dicts in and numbers out:

```
outcome(action, when)                      -> (signal, when)            the latest-wins rule, one event
decay(stats, to)                           -> stats                      bring a row's totals to `to`
update(stats, signal, tags, when)          -> stats                      one outcome into the totals
rebuild(history_rows, now)                 -> stats                      the same, from scratch
tastes(stats)                              -> {tag_slug: taste}          centred, scaled, shrunk
score(tags_of_event, tastes, similarity)   -> float                      p-norm, +/- apart, discounted
rank(events, tastes, similarity)           -> [event_id, ...]            score desc, start asc
```

`recommender/tests/` on synthetic users, the six cases from the design: the habitual
disliker, one strong tag beating many lukewarm ones, duplicates discounted (asserted
off in v1, on in v2), a new tag inheriting from neighbours (identity matrix in v1, so it
inherits nothing, asserted), a new user getting soonest-first, and `rebuild` equal to a
sequence of `update`s. Own `pyproject.toml`, no dependencies, `python -m pytest -q`, a
`recommender.yml` workflow shaped like `llm-service.yml`.

Backend `app/ranking.py`: the interaction and RSVP routes call `update` in the same
transaction as their insert; `/feed` reads the user's stats rows and the candidate rows
(the feed already has `keywords_json` and `tags_json` per row), calls `tastes` and
`rank`, and returns in that order. `/feed` gains `sort=recommended|soonest`, default
`recommended`; `soonest` is the baseline for the eval and an escape hatch. Query strings
need no Ingress change.

Packaging: `backend/pyproject.toml` lists `recommender` as an editable path dependency
(`[tool.uv.sources] recommender = { path = "../recommender" }`). `backend/Dockerfile`
copies `recommender/` before `uv sync`, which works because the build context is the
repo root. `backend.yml` already checks out the whole repo, so CI needs no change.

### v2: tag similarity

*2026-11-05: the discount half is in without the encoder. The nightly pass writes
`tag_similarity` from co-occurrence (`pecking.cooccurrence`) and the feed reads it
for the discount only; inheritance and merging still wait for the encoder vectors
below. The same pass writes `user_neighbours`, and a score now has a clock part and
a neighbours part (`docs/decisions/0007-reasons-and-streams.md`).*

- `tag_embeddings (slug PK, embedding vector(768), model, updated_at)`: one vector per tag
  from the gateway, same model and dimension as the chunks.
- Retrofit with PPMI co-occurrence over the event tag bags, then store the top-k
  neighbours per tag in `tag_neighbours (slug, neighbour, similarity)`. One migration.
- `python -m app.ranking --refresh-tags` does both. Compose: a `ranker` one-shot after
  `embedder`. Kubernetes: a CronJob at 07:50 UTC, after the embedder's 07:45. Daniel's
  files; same env block as `55-enricher.yaml`.
- The package reads the neighbour table as the similarity matrix: the discount turns on
  (a talk tagged `ai` and `machine-learning` stops double-counting) and the neighbour
  prior turns on (`llm-agents` inherits from `ai` until it has evidence). The feed still
  never calls the gateway: it reads a table the nightly pass filled, and an empty table
  is the identity.
- Merge candidates for the keyword admin come from encoder similarity alone, as the
  design says; the retrofitted similarity feeds only the discount and the prior.

### v3: paging

Simon's keyset paging (PR 10) orders by `start_time`. A score order has no natural
cursor, so the two have to be reconciled before paging ships: either page over the
soonest order and let the frontend rank the loaded pages, or page over a per-session
snapshot of scores. Decide with Simon before either lands.

*2026-11-06: PR 10 merged with the ranked feed. Keyset paging applies to `sort=soonest`,
where `(start_time, id)` is the order. `sort=recommended` stays one response with
`next_cursor` null, so the deck and Catalog still get every event. Paging the ranked
order (a per-session snapshot of scores) is still open.*

### v4: impressions

`POST /impressions {event_ids}` from the frontend in batches, a table of (user, event,
first seen), the "ignored" outcome at 0 written by the nightly pass once an event has
passed, and a line in `60-ingress.yaml`. Contract change, team PR. Deferred by decision
on 2026-10-29.

### Eval

`backend/eval/ranking_eval.py`: for every user with enough outcomes, hold out the latest
one, rank with the rest, and count how often a going or interested event outranks a
disliked one. Pairwise accuracy; a coin flip is 50%, `sort=soonest` is the baseline.
Seed a few synthetic users for the demo database so the number exists before real
history does.

### Frontend (Austin)

Nothing for v1: "For you" already shows the backend's order, and the client-side filters
preserve it. Later, a "why this is here" line on the panel (the two tags that scored
highest), which needs a field on `EventCard` and so a contract change.

## Contract changes, one team PR before anything else

- `contracts/openapi.yaml`: `GET /me/profile`, `PUT /me/profile`, `POST /me/picks`, and
  the optional `sort` parameter on `GET /feed`.
- `contracts/profile.schema.json`, and an example profile in `contracts/fixtures/` for
  the mock and the tests.
- Unchanged: `event.schema.json`, `EventCard`, the interaction and RSVP endpoints.

## Build order

| Phase | Work | Owner | Done when |
|---|---|---|---|
| 0 | Contracts PR above | Team, Austin drafts | CI green, PR merged |
| 1 | Pecking Order v1: package + tests, stats migration, `app/ranking.py` with update-on-write and `--rebuild`, `/feed` sorted, `sort=` param, eval script with seeded users, Dockerfile and pyproject wiring | Austin; Russell reviews the backend parts | Two seeded users see different orders; a new user sees soonest-first; `--rebuild` reproduces the live totals; eval prints a number above 50% |
| 2 | Scout v1: profile migration, profile routes, `app/scout.py`, `/me/picks`, tests with the mocked gateway; `/profile` and `/scout` pages, `api.js`, `mock.js` | Austin, with Russell on routes | With a key: five picks with reasons in under 10 s; without: the page says Scout needs the model; mock mode works offline |
| 3 | Scout hardening: candidate cap with retrieval narrowing, the five-profile eval, committed report | Austin | Report in `backend/eval/scout/`, cap exercised in a test |
| 4 | Pecking Order v2: tag embeddings, PPMI retrofit, neighbours table, `--refresh-tags`, compose one-shot and CronJob, discount and prior on | Austin for the package and adapter; Daniel for compose and k8s | A synonym pair stops double-counting in a test; eval number does not drop |
| 5 | Bridge and extras: tastes in Scout's prompt, paging decision with Simon, impressions | As each item falls out | Each is its own PR |

Phases 1 and 2 are independent and can run in parallel if someone else takes one.
Phase 1 is the better first demo: it changes what every user sees and needs no key.
Migration numbers are assigned when each lands, so phases do not block each other.

## Risks worth saying out loud

- Scout's quality is only as good as the profile and the first 160 characters of each
  description. The eval is the check; the retrieval fallback is the lever.
- The free tier's tokens-per-minute cap is Scout's real ceiling, not the daily count.
  Demo with one key, not five people pressing the button at once.
- Pecking Order without impressions over-reads enthusiasm. Say so when showing it.
- Without a Gemini key there are no keywords, so the bag is the rule tags only. Pouring
  taxonomy slugs in (above) is what keeps v1 demoable in stub mode.
- Ranking and paging have not been reconciled (v3). Neither should ship assuming the
  other's order.
- `/feed` still ignores `limit`; ranking all upcoming events per request is fine at the
  current few hundred and should be re-measured past a few thousand.
