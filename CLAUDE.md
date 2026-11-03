# Yardbird (repo: opentowork)

AC215 class project. A web app that scrapes event listings from websites, uses an LLM to turn raw pages into structured event records, stores them in Postgres, and shows each user a personalized feed they can like / dislike / skip and RSVP to.

## Product scope

1. **Scrape** event listings (social, career, academic). MVP: the Harvard sources in `contracts/fixtures/targets.json` (catalogue of every surveyed site: `extractor/SOURCES.md`). Later: a crawler that discovers more.
2. **Extract** with an LLM: raw HTML (later images and emails) becomes records matching `contracts/event.schema.json`.
3. **Store** events and users in Postgres (pgvector extension later).
4. **Feed**: users log in, scroll events, mark each like / dislike / skip. A recommender uses those signals. MVP: weight events by which sources the user likes. Later: embedding similarity.
5. **RSVP**: users RSVP and see a list of their upcoming RSVPs.

6. **Ask** (RAG): events are chunked and embedded after ingest (`python -m app.rag`, the `embedder` one-shot); `POST /ask` retrieves the nearest chunks from pgvector (or by Postgres full-text search: `RAG_RETRIEVAL`) and the LLM answers from them, citing the events. See `docs/decisions/0003-rag.md` and `0005-fts-retrieval.md`.

Post-MVP: the recommender over those signals and embeddings, Google Calendar integration, WhatsApp reminders and a WhatsApp chatbot.

## Decisions already made

- Backend: Python + FastAPI. Extractor and crawler: Python. Frontend: React (Vite). Database: Postgres.
- Every LLM call goes through an OpenAI-compatible API (`POST /v1/chat/completions`, `POST /v1/embeddings`) at `LLM_BASE_URL`. The variable includes the `/v1` suffix, like the OpenAI SDK's `base_url`. The switch between providers must be a URL change, never a code change.
- Cloud is **GCP** (Compute Engine, GKE), on AC215 course credits. Not AWS, not Bedrock.
- `llm-service` is a **gateway**: OpenAI-compatible downstream, Gemini's native API upstream. Chat is `gemini-3.5-flash-lite`; embeddings are `gemini-embedding-2` at **768 dimensions, fixed**. Google credentials live in the gateway only; nothing else in the repo holds them. See `docs/decisions/0001-llm-serving.md`.
- The gateway reaches Gemini through AI Studio (`UPSTREAM_API_KEY`, free tier) or **Vertex AI** (billed to `yardbird-ac215`, so the course credit), picked by `UPSTREAM_BASE_URL` alone. **Vertex is the default** in compose and on GKE, so model calls use the credit. It never uses a key: Application Default Credentials locally (compose mounts the gcloud login; `gcloud auth application-default login` once per machine), Workload Identity on GKE (`deploy-gke.sh vertex-iam` grants `roles/aiplatform.user` to the `llm-service` service account). Without Google credentials a Vertex URL falls back to stub mode (checked once at startup) unless `REQUIRE_UPSTREAM` is on. Both `UPSTREAM_*` lines in the root `.env` opt back into AI Studio. Vertex has no batch embedding call, so the gateway embeds one input per call there. Vectors from the two match exactly. See `docs/decisions/0004-vertex-ai.md`.
- Embedding vectors are 768-dimensional and the model does not change. pgvector cannot index above ~2000 dimensions, and changing embedding models invalidates every stored vector even if the dimension matches.
- Retries belong to the gateway, not its callers. A 502 from `llm-service` means the call was already retried; treat it as permanent and move on.
- Pacing is the caller's: the extractor keeps `LLM_MIN_INTERVAL_S` (4 s) between model calls, and the backend's client has the same knob (`LLM_MIN_INTERVAL_S`, default 0; compose passes it to the enricher and embedder). Gemini's free tier (measured 2026-10-19): gemini-3.5-flash-lite 15 requests a minute and 500 a day; gemini-3.6-flash only 5 a minute (so `LLM_MIN_INTERVAL_S=13`); gemini-embedding-2 100 contents a minute. A day of extractor runs can use the lite model's 500 up, and `CHAT_MODEL=gemini-3.6-flash` on llm-service is the config-only way around it.
- Later: self-host the **chat model only** on a GCE GPU instance via vLLM. Embeddings stay on Gemini.
- Every service has a Dockerfile and runs via `docker-compose.yml`. Kubernetes manifests go in `k8s/` later, one per service.
- Schema changes are Alembic migrations in `backend/alembic/versions/`, one per change, applied by `alembic upgrade head` when the backend container starts.
- Teammates work in parallel against `contracts/`. Changing a contract is a team decision, made in the same PR as the consumers' updates.
- Every Python service is a uv project: `pyproject.toml` + `uv.lock` (`uv sync`, `uv run ...`), Dockerfiles install with `uv sync --frozen --no-dev` and put the venv first on PATH, CI uses `astral-sh/setup-uv`. No requirements.txt anywhere. After editing dependencies run `uv lock` and commit the lock.
- Data versions are traceable, not snapshotted (`docs/data-versioning.md`): `GIT_COMMIT` is baked into the images (`GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up --build`), the extractor's `summary.json` carries `run_id` and `provenance` (commit, targets and schema hashes), `extracted_at` on a row is its run id, the enricher and embedder summaries carry the commit and their prompt/chunk versions, the backend logs `data versions:` at startup.
- RAG: `event_chunks` (pgvector, HNSW, cosine) holds one row per chunk (`app/chunking.py`: ~1000 chars, header repeated); the embedder skips events whose `embedded_hash` is unchanged and prunes hidden/duplicate/past ones; `/ask` returns only the events the model cited. Retrieval is `RAG_RETRIEVAL`: `vector` (default), `fts` (generated `search_vector` tsvector + GIN on the same chunks, question lexemes OR'd minus filler and corpus-wide words) or `hybrid` (reciprocal rank fusion); vector falls back to fts when the question cannot be embedded; one event per title (the soonest copy). Measured in `backend/eval/RETRIEVAL_REPORT.md` (`eval/run_retrieval_eval.py`, 33 labelled questions: vector recall@6 95%, fts 68%, hybrid 90%; fts fails paraphrases); decided in `docs/decisions/0005-fts-retrieval.md`. In stub mode the embedder writes nothing and `/ask` answers 503 unless `LLM_ALLOW_STUB=true`. See `docs/decisions/0003-rag.md`.
- Tags come in two families. **Topics** are the fixed, user-facing vocabulary in `contracts/taxonomy.json` (categories, subcategories under them, flat general tags in display groups); slugs are permanent, descriptions are the model's classification rules. **Keywords** are an open, model-generated set for the recommender. Classification runs in the backend after ingest (`python -m app.enrich`), never in the extractor, whose `category` and `tags` are hints. Admin edits are overrides on top of the automatic set. The classifier runs rules-only while llm-service is in stub mode, and re-classifies an event only when its content hash changed. See `docs/decisions/0002-tagging.md`.
- The feed ranking (Pecking Order: `recommender/` is the math, `backend/app/ranking.py` the storage) scores one flat bag per event: the classifier's keywords **plus** the taxonomy slugs (reversed from 2026-10-29 so stub mode still ranks; decision 0006). Explicit signals: going +2, interested +1 (an RSVP or the heart), disliked −2; the RSVP wins, else the latest interaction; a skip is no signal. Implicit signals (`POST /signals`: impressions, dwell ms, panel opens, link clicks, passes, each with list position; surfaces `deck` = the Discover swipe page, the landing page at `/`, `catalog` = the browsing grid at `/catalog`) become per-pair pseudo-outcomes via `recommender/engagement.py` — a logistic model with hand-set priors, refit nightly against explicit outcomes once ≥300 pairs exist; an explicit outcome retracts the pair's implicit contribution. New users rank by `population_tastes` (hierarchical shrinkage toward the crowd, not zero), and an exploration pass (`pecking.diversify`) spreads categories through the top of a thin user's feed — variety to learn from, fading to a 0.2 floor by ~10 outcomes (never off: a feed that only serves what it knows cannot notice a taste that changed). `EventCard.reason` says why a card is placed (`for-you`, `popular`, `explore`); the deck shows it as a chip. Per-user totals (`user_stats`, `user_tag_stats`) are a cache moved in the same transaction as every write, inside a savepoint so a failure never loses the write; `python -m app.ranking --rebuild` repairs, `--offline` is the nightly pass (refit weights → rebuild → population). `GET /feed?sort=soonest` is the unranked baseline. See `recommender/DESIGN.md` and `docs/decisions/0006-engagement-signals.md`.

## Folder layout

```
contracts/      event.schema.json, target.schema.json, profile.schema.json, taxonomy.json (+ schema), openapi.yaml, fixtures/, validate_fixtures.py  (shared agreements)
backend/        FastAPI app: app/main.py (routes), app/db.py (SQL), app/security.py (passwords, JWTs), app/taxonomy.py + app/tagging.py (taxonomy sync, rule tags), app/enrich.py + app/keywords.py + app/llm.py (the classifier), app/chunking.py + app/rag.py (the RAG index and /ask), app/ranking.py (Pecking Order's totals and the ranked feed), alembic/ (migrations), tests/, eval/ (classifier scoring); pyproject.toml + uv.lock
extractor/      main.py CLI, pipeline.py, details.py (event pages), parsers/ (localist, trumba, tribe, ics, jsonld, llm), normalize.py, validate.py, tests/, dev/fake_gemini.py; SOURCES.md lists every site
frontend/       Vite + React app (see frontend/README.md); BACKEND_NEEDS.md lists what it needs from the backend
llm-service/    main.py: OpenAI-compatible gateway on :8001 (Gemini upstream via Vertex AI or AI Studio; stub mode without credentials), eval/
recommender/    DESIGN.md + PLAN.md (the ranking design and build plan); recommender/pecking.py + engagement.py (the math, a pure uv package), tests/
synthetic/      the synthetic population: archetype users simulated against the real recommender code (TRIPOD-style), measuring personalized vs population/chronological/random; results committed under synthetic/results/
crawler/        README only (discovers event URLs, emits targets.json format)
k8s/            one manifest per service, CronJobs (extractor 07:00, enricher 07:30, embedder 07:45, ranker 07:55 UTC), the Ingress, deploy-gke.sh
assets/logo/    brand assets, use in README and frontend
docs/decisions/ numbered decision records for choices the whole team depends on (0001 LLM serving, 0002 tagging, 0003 RAG, 0004 Vertex AI, 0005 FTS vs embeddings, 0006 engagement signals)
docs/data-versioning.md  which data version each container uses; docs/milestone2/  the Milestone 2 write-up, evidence logs, retrieval example
.github/workflows/  contracts.yml (fixtures + openapi lint), backend.yml (tests against a pgvector Postgres service), llm-service.yml, extractor.yml, recommender.yml (tests)
docker-compose.yml  postgres (pgvector) + backend + llm-service + extractor (one-shot) + enricher (one-shot, after the extractor) + embedder (one-shot, after the enricher) + ranker (one-shot, after the embedder) + frontend
docker-compose.dev.yml  dev overlay: bind-mounts each service's source (an anonymous volume keeps the image's .venv / node_modules visible), --reload, Vite dev server instead of nginx
```

## How to run

```bash
docker compose up --build          # everything; frontend at http://localhost:5173
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build   # dev mode: source mounted, backend/llm-service reload on save, frontend is the Vite dev server, one-shots run current code (or COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml in .env)
docker compose logs extractor      # ends with a per-source table; structured sources need internet, LLM sources need llm-service in proxy mode (a Gemini key, or Vertex)
docker compose logs enricher       # the classifier's summary JSON; "mode": "stub" means rules only, no model call
docker compose logs embedder       # the RAG index summary; nothing is written in stub mode
docker compose logs backend | grep "data versions"   # commit, schema revision, taxonomy version
GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up --build   # bakes the commit into the images and run reports
cp .env.example .env               # set UPSTREAM_BASE_URL / UPSTREAM_API_KEY there only to use an AI Studio key instead of Vertex (compose reads the ROOT .env; llm-service/.env is ignored by compose)
gcloud auth application-default login   # once per machine: compose's llm-service then calls Vertex AI on the course credit (needs roles/aiplatform.user); without it, stub mode
EXTRACTOR_ARGS=--fixtures docker compose up --build   # offline: extractor posts the 25 fixture events instead
curl -i http://localhost:8000/feed # 401: every route but /health, /auth/*, and ingest needs a token
curl -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' -d '{"question":"any AI talks?"}' localhost:8000/ask   # RAG; 503 in stub mode
EMBED_ARGS='--ask "any AI talks?"' docker compose run --rm --no-deps embedder   # prints the retrieved chunks and the answer
ADMIN_EMAILS=you@college.edu docker compose up -d backend   # or put it in .env: that account is an admin on its next login
docker compose down -v             # stop and wipe the database
```

Ports: backend 8000, llm-service 8001, frontend 5173, postgres 5432 (user/password/db all `yardbird`).

One service outside Docker (for fast iteration), with the rest in compose:

```bash
cd backend && cp .env.example .env && uv sync && uv run uvicorn app.main:app --reload
cd frontend && cp .env.example .env && npm install && npm run dev
cd extractor && cp .env.example .env && uv sync && uv run python main.py
cd llm-service && uv sync && uv run uvicorn main:app --port 8001 --env-file .env   # llm-service has no load_dotenv; --env-file is what reads llm-service/.env
# uv sync makes ./.venv from uv.lock. On Windows keep it short: UV_PROJECT_ENVIRONMENT=C:\venvs\yb-backend uv sync (psycopg's DLL fails past the 260-character path limit).
```

## How to test

- Extractor, unit: `cd extractor && uv sync && uv run pytest -q` (saved pages and API responses; no network, key, or backend).
- Extractor, live without posting: `uv run python main.py --dry-run [--only harvard_seas]`, then read `rejected.jsonl` in the run folder it prints.
- Extractor, end to end: `docker compose up --build`, then `docker compose logs extractor` (per-source table) and `curl -H "Authorization: Bearer <token>" localhost:8000/feed`. A second `docker compose up extractor` must report everything as `updated`, nothing `new`.
- Extractor LLM path with no Gemini key: run `python extractor/dev/fake_gemini.py` and start llm-service with `UPSTREAM_BASE_URL=http://127.0.0.1:8002/v1beta UPSTREAM_API_KEY=fake`. Career Services events then flow through the real gateway; the fake's invented event must be rejected.
- Classifier with no Gemini key: same fake Gemini and gateway, then `cd backend && python -m app.enrich --force`. Every event gets a model category, and the "Harvard" and year keywords the fake adds must be absent from `/feed` cards. `python eval/run_eval.py` scores the fixtures; unit tests (`tests/test_enrich.py`) use a mocked gateway and need neither.
- Contracts: `python contracts/validate_fixtures.py` and `npx --yes @redocly/cli@latest lint contracts/openapi.yaml` (both run in CI on every push).
- Frontend: `cd frontend && npm test` (Vitest: formatters and the mock backend's behavior).
- End to end: `docker compose up --build`, then check the things listed under "How to run", sign up at http://localhost:5173, and press I'm Going on an event. It should add a row: `docker compose exec postgres psql -U yardbird -c "select * from rsvps"`.
- Backend: `cd backend && uv sync && uv run alembic upgrade head && uv run pytest` against a running Postgres (`docker compose up -d postgres`; it must be the pgvector image). Tests create their own users and events. `tests/test_rag.py` runs the whole RAG flow against a fake gateway whose embeddings are a bag of words, so similarity is real; its `clean_index` fixture empties `event_chunks`, so do not run it against a database whose index you want to keep. Same suite in CI (`backend.yml`).
- Ranking: `cd backend && uv run pytest tests/test_ranking.py tests/test_signals.py -q` (Postgres; the signals suite rewrites `population_tastes`). By hand: `uv run python -m app.ranking --check` (stored totals against a rebuild from rsvps, interactions and signal aggregates; exit 1 on a mismatch), `--rebuild`, `--offline` (the nightly pass), `--show --user N` (that user's tastes). Package only: `cd recommender && uv run pytest -q`. Synthetic lift: `cd synthetic && uv run python -m synth simulate` (report under `synthetic/results/`).
- RAG by hand: `python -m app.rag --dry-run` (chunks and calls, writes nothing), `python -m app.rag --ask "any AI talks?" [--retrieval fts]` (prints the full-text query, the retrieved events with scores, then the answer), then `POST /ask` with a token. Retrieval comparison: `backend/eval/README.md`. Needs llm-service in proxy mode, or `LLM_ALLOW_STUB=true` to accept placeholders.
- Tags, by hand: `curl -H "Authorization: Bearer <token>" "localhost:8000/feed?category=arts&tag=free"` and `localhost:8000/tags` (counts per tag). After editing `contracts/taxonomy.json`, `python contracts/validate_fixtures.py`, then restart the backend (it re-syncs the `tags` table) and run `python -m app.tagging --all` to recompute the rule tags.
- llm-service: `cd llm-service && uv sync && uv run pytest tests -q` (no key, no network).
- Without Docker, any Postgres 16+ with the pgvector extension works for the backend; set `DATABASE_URL`. Keep venvs on a short path (`UV_PROJECT_ENVIRONMENT`): psycopg's DLL fails to load past the 260-character path limit, which the OneDrive repo path hits.

## Conventions

- Timestamps are ISO 8601 with an explicit offset. Postgres columns are `TIMESTAMPTZ`.
- `(source_id, external_id)` identifies an event; ingest upserts on it. The upsert only writes the scraped columns: `hidden`, `duplicate_of`, and `admin_overrides` belong to admins and survive every run. Anything shown to a user reads from the `events_effective` view, never from `events` directly.
- Admin routes answer 403, never 401, to a signed-in non-admin: the frontend signs the user out on any 401.
- `EventCard` (what the API returns) is a flattened view of an event plus per-user fields. It is deliberately not the same shape as `event.schema.json`.
- Backend paths follow `contracts/openapi.yaml` exactly, including the odd mix of `/feed` and `/api/v1/events/ingest`. Do not "tidy" paths without changing the spec.
- Config comes from environment variables. Each service has a `.env.example`; real `.env` files are gitignored. docker-compose sets variables explicitly and does not read the services' `.env` files (it does read the repo-root `.env` for the `${...}` defaults).
- Every stub entry file starts with a comment saying what it stubs, what it does, and what the real version should do. Keep that comment accurate when you replace the stub, then delete it when the stub is gone.
- Docker build context for backend, extractor, and frontend is the repo root so images can include `contracts/` (the frontend's mock imports the fixtures). Other services build from their own folder.
- Python 3.12 (`requires-python >=3.12`), no framework beyond FastAPI + psycopg; pgvector vectors are passed as text (`'[...]'::vector`), no client library. JavaScript (not TypeScript) in the frontend until the team decides otherwise.
- A frontend page must not share a prefix with a backend route: the Ingress gives `/admin` and `/ask` to the backend, so the pages are `/manage` and `/chat`.

## Extractor notes

- Pipeline: targets -> fetch (httpx; playwright opt-in) -> parse -> normalize -> validate -> `POST /api/v1/events/ingest`, one target at a time. Prefer structured data; the LLM is for pages without it. Source catalogue and status: `extractor/SOURCES.md`.
- Targets follow `contracts/target.schema.json`: the crawler's five fields plus optional `parse`, `fetch`, `timezone`, `category`, `name`. Crawler output works as is (`--targets <file>`).
- Ingest rejects a whole batch with 422 if one record is invalid, so the extractor validates every record with the backend's exact validator first. Absent optional fields are omitted, not null (`description` is not nullable).
- The model returns local wall-clock times; the zone is attached in code (`normalize.parse_time`) because the model gets DST offsets wrong. Never ask it for offsets.
- LLM targets are skipped while llm-service is in stub mode, so invented events never reach the feed. Unchanged page text reuses the cached model answer (`CACHE_DIR/extractions`): no call, events still posted. `--force` overrides.
- No extractor retries; a 502 from the gateway is final for that page. Failed targets land in the run's `failed.json`.
- Do not disguise the client to get past bot blocks. HSPH and Kempner (Pantheon) 403 every Python client and are candidates only.
- Dedupe (`dedupe.py`) runs before posting. Same title and venue within a source becomes one recurring card (next date, `recurring` tag, other dates in the description, ID `series-<hash>` so the row moves forward as dates pass). Same title and start minute in a later source is dropped; `targets.json` lists the Gazette last so the specific source wins. Ingest only upserts, so rows the extractor stops sending stay until deleted.
- Tags come from a controlled vocabulary (`tags.py`: format, topic, audience, logistics), not raw source labels. Add new tags there. Logistics tags (`free-food`, `registration-required`...) are matched against the whole description, since they sit at its end; format and topic only against its first 1200 characters. The Tags menu always offers `free-food` as a Quick pick. Catalog (the browsing grid at `/catalog`) filters by them (`?tags=`, any of), by *type* (`?types=`; the UI's word for `category`, kept distinct from tags), hides types and tags (`?hide_types=`, `?hide_tags=`) and by keyword (`?q=`), client-side over the loaded feed (`frontend/src/filters.js`, URL in `useFilters.js`, which changes several params in one update because two react-router updates in one click overwrite each other); recommended tags come from the user's saved and hearted events.
- `EventCard` carries `source_url`, `tags` and `location_address` (optional in `openapi.yaml`); the panel shows the source link and tag chips.
- Multi-day: last day after first day and at least 20 hours, with an end at exactly midnight exclusive (the Gazette's all-day convention). Same rule in `extractor/normalize.is_multi_day` (tags `multi-day`) and `frontend/src/format.js eventSpan` (label, date range). A series of all-day or exhibition occurrences merges into one span in `dedupe.py`. Catalog shows no multi-day tiles: they are in `MultiDayMenu` (above the list, and per day header in By date) and on their own page, `/multi-day`.
- Frontend motion uses the View Transitions API: the app is on `createBrowserRouter` (needed for `viewTransition` on links and `setSearchParams`), and `motion.js` wraps non-navigation state changes. Only elements near the viewport get a `view-transition-name`; naming all ~240 tiles made every transition stall. A named element is its own stacking context, so anything holding a menu (`.toolbar`, an open `.day-header`) needs an explicit z-index. Page titles keep a fixed text per page so transitions never redraw them; the nav highlight is one named `nav-pill` that slides between links. Each page's title has its own name (`page-title-discover`, ...; class `page-title`): one shared name made the browser stretch one title into the other's size between tabs. Pages load through `useEventList`, which shows the session's last list at once and refreshes in the background.
- LLM targets follow the listing's next page (`parsers/paging.py`: `rel="next"`, else `/page/N+1/` or `?page=N+1`) until the last page, a page entirely past the lookahead window, or `MAX_LISTING_PAGES` (25). Each page is its own cached extraction and is checked against its own text; a failure on a later page keeps the earlier pages. Reading only page 1 lost about 94% of Career Services events (17 pages of 10).
- Each event's own page fills what its listing or feed left out (`details.py`): every LLM-read event, and any other event missing its description or (when not online) its place. JSON-LD on the page first, else one small model call for description, venue and address, each checked against the page text; meta description as the last fallback (and the only one in stub mode). Cached by URL for `DETAIL_MAX_AGE_HOURS`. Model calls are paced `LLM_MIN_INTERVAL_S` apart (4 s: Gemini's free tier allows ~15/minute; the unpaced first run hit 429s); this is pacing, not retrying. LibCal's "Begin Registration" prefix is stripped and its "(Online)" sessions are tagged `virtual`.
- Places are links (`frontend/src/format.js eventPlace`): a venue to Google Maps (address, else name near Harvard), an online event, shown as Online, to its page.
- Known gaps: detail pages give only description and place (not images or registration links). Ingest never deletes, so stale rows need a manual cleanup (or `docker compose down -v`).

## What is a stub vs real

| Piece | Status | Stub behaviour | Real version should |
|---|---|---|---|
| `contracts/*` | **Real** | The schema, spec, and fixtures are the actual agreements | Evolve by team decision only |
| `docker-compose.yml`, Dockerfiles | **Real** (dev-grade) | Dev servers, no secrets management | Production images and `k8s/` manifests |
| CI | **Real** | `contracts.yml` validates fixtures and targets, lints spec; `backend.yml` (pgvector Postgres service, migrations, tests), `llm-service.yml` and `extractor.yml` run the tests from each lockfile | |
| `backend` ingest + schema | Real logic, stub-grade | Validates against the schema, upserts. Alembic migrations run on container start | Service credential on ingest |
| `backend` auth | **Real** | Register, login, JWT bearer tokens (Argon2 hashes, 24h expiry). Every account has a role, `user` or `admin`; `ADMIN_EMAILS` promotes listed addresses on register/login, `GET /me` reports the role | |
| `backend` admin | **Real** | `/admin/*` (403 without the role): list and search every stored event with like/dislike/RSVP counts, hide, mark as duplicate, field overrides kept in `events.admin_overrides` so re-ingest cannot undo them (reads go through the `events_effective` view), add events by hand under `source_id` `manual`, per-source stats, list users and change roles | |
| `backend` `/feed` | Real logic, stub-grade | Upcoming, visible events whose latest interaction from the user is not a dislike (so Not for me can be undone), in Pecking Order (`sort=recommended`, the default: the user's keyword tastes, soonest first among equals, so a new user or an unclassified database gets soonest first; `sort=soonest` is the plain order), with real `rsvp_status` and `liked`, tag fields, and `category`/`subcategory`/`tag` filters (OR within, AND across). Ignores `limit`/`cursor` | Cursor paging; tag similarity and inheritance (`recommender/PLAN.md` v2) |
| `backend` tags | **Real** | `contracts/taxonomy.json` is mirrored into `tags` (migration 0006 seeds, startup re-syncs). Ingest applies rule tags per event (`app/tagging.py`: category hint, source labels, logistics flags, evening/weekend/multi-day from the clock) into `event_tags`; admin adjustments live in `event_tag_overrides`; `event_effective_tags` combines them. `GET /tags` with counts, `PUT`/`DELETE /admin/events/{id}/tags`. `python -m app.tagging` backfills events that have no tags | |
| `backend` classifier | **Real** (unmeasured) | `python -m app.enrich` (compose `enricher` one-shot after the extractor; k8s CronJob 07:30 UTC): rules for anything untagged, then one gateway call per ten events whose content hash changed, with a response schema whose enums are the taxonomy. Its category/subcategory rows replace the rules' (`set_by = 'llm'`), general tags add to them, keywords go through `app/keywords.py` (normalize, blocklist, aliases, merges, bans). Rules only while llm-service is in stub mode. `POST /admin/events/{id}/retag`, `/admin/keywords` list/merge/ban. `backend/eval/run_eval.py` scores the fixtures against `eval/labels.json` | Run the eval with a real key and commit the report; embedding-based keyword merge (pgvector) |
| `backend` `/events/{id}/interaction` | **Real** | Records for the token's user, 404 on unknown id. `EventCard.liked` ("I'm interested") is true while the latest one is `like`; the frontend sends `skip` to take it back | Recommender uses the signals |
| `backend` RSVPs | **Real** | `POST`/`DELETE /events/{id}/rsvp` with `going` or `interested`, `GET /me/rsvps`. Always need a token | |
| `backend` RAG + `/ask` | **Real** (measured: `eval/RETRIEVAL_REPORT.md`) | `python -m app.rag` (compose `embedder` after the enricher; k8s CronJob 07:45 UTC): chunks changed events (`app/chunking.py`), embeds them through the gateway, stores `event_chunks` (pgvector, HNSW). `POST /ask`: embed the question, nearest chunks among upcoming visible events, one chat call with a JSON schema, returns the answer and the cited events as EventCards. 503 in stub mode | Date filters parsed from the question; refresh `eval/retrieval_questions.json` each semester |
| `extractor` | **Real** | Structured sources through their APIs/feeds/JSON-LD; other pages through llm-service, every page of a paginated listing (skipped while it is in stub mode), then each event's own page for a missing description or place. Normalizes, validates, posts per target, writes a run report. `--fixtures` posts the fixture file | Images and registration links from detail pages, images and emails |
| `llm-service` | **Real** | Gateway to Gemini when `UPSTREAM_*` is set, through AI Studio (key) or Vertex AI (Google credentials, course credit): enforces JSON against the caller's schema, pins 768 dimensions, owns retries, holds the credentials. Without a key it runs in stub mode (schema-shaped placeholder values) so compose works | Chat on self-hosted vLLM (Phase 2) |
| `frontend` | **Real** | Every screen works against the backend, including Ask at `/chat` (`POST /ask`; mock mode answers by keyword match) and the admin pages under `/manage` (not `/admin`, which the Ingress routes to the backend API; shown to the `admin` role from `GET /me`: event list with filters, edit with overrides, hide, duplicate, add by hand, sources, users and roles). `VITE_USE_MOCK=true` builds it against `src/mock.js` instead (fixture events, per-user saves and admin state in localStorage; emails starting with `admin` are admins) | Paging, `/ask`, display fields in `frontend/BACKEND_NEEDS.md` |
| `k8s` | **Real** | One manifest per service, CronJobs for the extractor, enricher and embedder, the Ingress (`/ask` routed), `deploy-gke.sh` vertex-iam/build/apply/url/destroy for GKE Autopilot. Verified on GKE in us-east1; llm-service on Vertex through Workload Identity is not yet run there | The crawler; vLLM (phase 2) |
| `crawler` | Placeholder | README only | See its README |
