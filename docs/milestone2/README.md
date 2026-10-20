# Milestone 2: a reproducible, containerized pipeline

Yardbird, AC215. This page maps the Milestone 2 deliverables to what is in the
repository, with the evidence from one clean run of the whole stack on
2026-10-19 (`docs/milestone2/evidence/`). Everything described here is on the
`milestone2` branch; commands assume the repo root.

| Deliverable | Where |
|---|---|
| 1. Virtual environment setup | [below](#1-virtual-environment-setup), `k8s/README.md`, `docs/decisions/0001-llm-serving.md` |
| 2. End-to-end containerized pipeline | [below](#2-end-to-end-containerized-pipeline), `docker-compose.yml`, each service's `Dockerfile` and `pyproject.toml`, `docs/data-versioning.md`, `evidence/` |
| 3. RAG pipeline (teams using LLMs) | [below](#3-rag-pipeline), `backend/app/chunking.py`, `backend/app/rag.py`, migration `0009`, `docs/decisions/0003-rag.md`, `evidence/ask-example.md` |
| 4. Vision or other modalities | Not applicable: Yardbird's inputs are text (HTML pages, feeds, APIs). Image and email inputs are on the roadmap, not in this milestone |
| 5. Application mock-up and skeleton | [below](#5-application), `frontend/DESIGN.md`, the running app at http://localhost:5173 |

## 1. Virtual environment setup

**Cloud.** GCP, on the AC215 course credit (decision
[0001](../decisions/0001-llm-serving.md)). The app runs on a **GKE Autopilot**
cluster (`yardbird`, region `us-east1`) with images in **Artifact Registry**
(`us-central1`; the two regions differ because us-central1 refused the first
cluster for lack of capacity, and cross-region pulls are fine). Public Cloud Run
is blocked by Harvard's organisation policy (`iam.allowedPolicyMemberDomains`),
which is why the gateway is a pod in the cluster rather than a Cloud Run service,
and why the planned self-hosted chat model goes on a Compute Engine GPU VM.

**Setup documentation.** [`k8s/README.md`](../../k8s/README.md) has the one-time
project setup (`gcloud services enable`, the registry, `create-auto`, the auth
plugin), the per-deploy steps (`./k8s/deploy-gke.sh build | apply | url |
destroy`), secrets handling (`k8s/SECRETS.md`: generated on the spot, never in a
manifest), and the local alternative (Docker Desktop's Kubernetes or minikube with
`kubectl apply -f k8s/`). The manifests are one file per service:

| File | Resource |
|---|---|
| `00-namespace.yaml` | the `yardbird` namespace |
| `10-postgres.yaml` | StatefulSet with a disk, `pgvector/pgvector:pg17` |
| `20-llm-service.yaml` | the Gemini gateway, internal only, `REQUIRE_UPSTREAM` on |
| `30-backend.yaml` | FastAPI, migrations in an initContainer |
| `40-frontend.yaml` | nginx serving the built app, same-origin |
| `50-extractor.yaml` | CronJob 07:00 UTC with a persistent cache |
| `55-enricher.yaml` | CronJob 07:30 UTC, the classifier |
| `57-embedder.yaml` | CronJob 07:45 UTC, the RAG index |
| `60-ingress.yaml` | one public address; only the browser's prefixes reach the backend |

**Screenshots of running instances.**
[`screenshots/running-instances.png`](screenshots/running-instances.png) is
`docker compose ps -a` with the long-running services healthy and the one-shots
exited 0; [`screenshots/docker-desktop.png`](screenshots/docker-desktop.png) is the
same containers in Docker Desktop with the engine and Kubernetes status. Both were
captured by Daniel on 19 October; [`screenshots/README.md`](screenshots/README.md)
describes each image. The app was also deployed to GKE that day (four pods, a
public load balancer, 719 events ingested by the CronJob) and the cluster was
destroyed the same day to preserve credit, so the screenshots are of the local
stack, which the deliverable accepts. The text equivalent for the run documented
below is [`evidence/docker-compose-ps.txt`](evidence/docker-compose-ps.txt).

## 2. End-to-end containerized pipeline

### Components

Every component is a container. The three Python services are **uv projects**: a
`pyproject.toml` with the dependencies and a dev group, a `uv.lock` that pins every
transitive version, and a `Dockerfile` that installs from that lock (`uv sync
--frozen --no-dev`) so the image, CI and a laptop get the same set.

| Container | Builds from | Dependencies | Does | Reads | Writes |
|---|---|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg17` | | the database, with the `vector` extension | | `pgdata` volume |
| `backend` | `backend/Dockerfile` | `backend/pyproject.toml` + `uv.lock` | applies Alembic migrations (head `0009`), then serves the API in `contracts/openapi.yaml` | `contracts/event.schema.json`, `contracts/taxonomy.json` | `events`, `users`, `interactions`, `rsvps`, `tags`, `event_tags` |
| `llm-service` | `llm-service/Dockerfile` | `llm-service/pyproject.toml` + `uv.lock` | OpenAI-compatible gateway to Gemini: JSON enforcement, 768-d embeddings pinned, retries, the key. Stub mode with no key | | nothing |
| `extractor` (one-shot) | `extractor/Dockerfile` | `extractor/pyproject.toml` + `uv.lock` | fetch → parse (Localist, Trumba, ICS, JSON-LD, or the model) → normalize → dedupe → validate → `POST /api/v1/events/ingest` | `contracts/fixtures/targets.json`, the web, its cache | run report in `extractor-cache`, events via the API |
| `enricher` (one-shot, after the extractor) | `backend/Dockerfile` | same as backend | `python -m app.enrich`: rule tags, then the model classifies changed events into the taxonomy and adds keywords | the database, `taxonomy.json` | `event_tags`, `event_keywords`, `events.enriched_*` |
| `embedder` (one-shot, after the enricher) | `backend/Dockerfile` | same as backend | `python -m app.rag`: chunk changed events, embed through the gateway, store vectors | the database | `event_chunks`, `events.embedded_*` |
| `frontend` | `frontend/Dockerfile` | `package.json` + `package-lock.json` | Node builds the Vite bundle, nginx serves it | the API | nothing |

### One command

```bash
cp .env.example .env            # optional: UPSTREAM_BASE_URL and UPSTREAM_API_KEY for the real model
GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up --build
```

`docker compose up --build` alone also works; `GIT_COMMIT` just bakes the commit
into the images so every run report says which code produced it. Compose starts
postgres, waits for its healthcheck, starts the backend (migrations first) and the
gateway, then runs the extractor, then the enricher, then the embedder, each
waiting for the previous one to exit 0, with the frontend up throughout. From a
fresh clone with no key the run completes in stub mode: structured sources are
scraped, LLM sources are skipped, rules tag the events, nothing is embedded, and
`POST /ask` answers 503 rather than inventing anything.

Build instructions per image, for use outside compose, are in `k8s/README.md`
("Build the images"); the GKE script builds the same four images for
`linux/amd64` and tags them with the commit.

### Data and version tracking

[`docs/data-versioning.md`](../data-versioning.md) is the full table. In short:

- Fixed inputs (targets, schemas, taxonomy, fixtures, eval pages, labels) are in
  git; the extractor writes their SHA-256 hashes into every run's `summary.json`.
- Every run has a `run_id` (its start time); every record it posts carries that
  time as `extracted_at`, so a stored event points at the run folder holding the
  exact record that was posted and the snapshot it came from.
- The classifier and the embedder store a content hash and the model name on each
  row they touch, and their summaries carry the git commit, the prompt or chunk
  version, and the taxonomy version.
- The backend logs `data versions: git_commit=… schema_revision=0009
  taxonomy_version=1 event_schema_sha256=…` at startup.

### Evidence

From the run on 2026-10-19 (commit in the logs), all in [`evidence/`](evidence/).
Two conditions of that run are worth stating, because they are part of the
evidence rather than a blemish on it:

- **The lite chat model's free-tier daily quota was already used up** by the
  day's earlier extractor runs: Gemini answered every `gemini-3.5-flash-lite`
  call with 429 ("limit: 500 … retry in 11h51m"). `evidence/quota-429.log` shows
  the gateway retrying three times with backoff and then answering 502 to the
  extractor, which logged the page and moved on; no caller retried on top. The
  run was repeated with `CHAT_MODEL=gemini-3.6-flash` on llm-service, the
  step-up model decision 0001 names, which is the config-only model switch the
  architecture promises. The embeddings model was unaffected. The summaries
  name the model that answered.
- **The extractor ran the four structured sources** (`--only harvard_seas,
  harvard_hbs,harvard_gazette,harvard_library`), not the three read through the
  model, because each of those costs a model call per listing page and per event
  page and the day's quota would not cover it; the real-model numbers for those
  three are in `extractor/README.md` and `llm-service/eval/REPORT.md`. The
  classifier and the embedder then ran over everything the extractor stored,
  first at 4.5 s per call (`LLM_MIN_INTERVAL_S`, right for the lite model's 15 a
  minute) and, once the step-up model turned out to allow only 5 a minute and 20 a
  day, again at 13 s per call. The embedder completed on the second pass; the
  classifier did not, because the day's 20 chat calls were already spent.


| File | What it shows |
|---|---|
| `docker-compose-ps.txt` | every long-running service up, the three one-shots exited 0 |
| `backend-startup.log` | migrations applied, the taxonomy synced, the data-versions line |
| `extractor.log` | the per-source table (found / ok / rejected / merged / new / updated) and the report path |
| `extractor-summary.json` | the run's `run_id`, `provenance` (commit, targets and schema hashes) and per-target counts and token use |
| `sample-events.json` | **sample output**: the first three records exactly as posted, for the **sample input** `contracts/fixtures/targets.json` |
| `enricher.log` | the classifier's summary JSON: events considered, classified, calls, tokens |
| `embedder.log` | the embedder's summary JSON: events embedded, chunks written, calls |
| `db-counts.txt` | per source: events stored, classified, embedded; and the index size by model |
| `feed-sample.json` | the first cards `GET /feed` returns for a fresh account |
| `quota-429.log` | the first attempt: the gateway's retries and 502 on the exhausted lite-model quota |
| `enricher-rerun.log`, `embedder-rerun.log` | the second, slower pass of each job after the per-minute limits were measured |
| `ask-example.md` | the retrieval example for section 3 |
| `../screenshots/pipeline-run.png` | an earlier run the same day with all seven sources, the three model-read ones included: 1,011 events (`screenshots/README.md` reads the table) |

**The numbers from that run.** `run_id` `20261019T191443Z`, commit `105a5d3`,
targets file SHA-256 `21e8858118b6…`, event schema `f1d26e2119c1…`
(all from `extractor-summary.json`).

| Stage | Result |
|---|---|
| Extractor | 4 sources, every target `ok`: 742 candidates found, **225 accepted and posted** (seas 37, hbs 4, library 43, gazette 141), 42 rejected (over, unreadable time, or failed a check), 475 merged as repeats of a series or of another source; 15 event pages read for missing descriptions or places; 18,156 model tokens. All 225 were `new` on the fresh database |
| Backend | migrations `0001` to `0009` applied at start; `data versions: git_commit=105a5d3 schema_revision=0009 taxonomy_version=1 …` in `backend-startup.log` |
| Classifier, first pass (4.5 s pacing) | 219 upcoming visible events pending; **1 batch of 10 classified** by `gemini-3.6-flash`, 21 batches refused with 429: first the 5-a-minute limit, then that model's 20-a-day limit (`enricher.log`) |
| Classifier, second pass (13 s pacing) | 0 of the 209 still pending: the day's 20 were gone (`enricher-rerun.log`). The remaining events carry their rule tags; the hash check means the next run with quota picks exactly these up |
| Embedder, first pass | 99 events, 157 chunks in 12 calls; 6 calls refused at the 100-contents-a-minute limit (`embedder.log`) |
| Embedder, second pass (13 s pacing) | **all 219 events, 324 chunks, 25 calls, 0 failures**, `gemini-embedding-2` (`embedder-rerun.log`, `db-counts.txt`) |
| Feed | 219 cards for a fresh account, soonest first (`feed-sample.json`) |

## 3. RAG pipeline

Design record: [`docs/decisions/0003-rag.md`](../decisions/0003-rag.md).

**Data collection** is the extractor (section 2): the corpus is the upcoming,
visible events in Postgres, refreshed daily, with the classifier's tags.

**Chunking** is [`backend/app/chunking.py`](../../backend/app/chunking.py). An
event's description is cut into windows of about 1000 characters at paragraph
then sentence boundaries, with 120 characters of overlap; each window is headed
by the event's title, time, place, category and tags, so a chunk matches on its
date and topic even when the paragraph names neither. Most events are one chunk;
a pasted conference programme becomes several.

**Vectorization** is the embedder, [`backend/app/rag.py`](../../backend/app/rag.py)
(`python -m app.rag`, the `embedder` container): for every event whose content hash
changed, embed its chunks through llm-service (`POST /v1/embeddings`,
`gemini-embedding-2` at 768 dimensions, 16 texts per call), replace the event's
rows, store the hash; one commit per 20 events; chunks of hidden, duplicate and
long-past events are pruned.

**Vector database integration** is migration
[`0009_event_chunks.py`](../../backend/alembic/versions/0009_event_chunks.py):
`CREATE EXTENSION vector`, the `event_chunks` table (event id, chunk index, text,
hash, `vector(768)`, model, time) with an HNSW index over cosine distance, cascading
from `events`. Retrieval is one SQL query that joins the nearest chunks onto
`events_effective`, so hidden or duplicate events are excluded at query time.

**The retrieval flow** behind `POST /ask`:

1. embed the question (same model);
2. `SELECT … ORDER BY embedding <=> $q LIMIT 24` among upcoming visible events,
   keep the best chunk per event, take the top 6;
3. one chat completion (`gemini-3.5-flash-lite`) with those chunks as the only
   context and a JSON schema `{answer, event_ids}`; ids not in the retrieved set
   are dropped in code;
4. return the answer and the cited events as `EventCard`s with the caller's RSVP
   and interest state.

**Usage**

```bash
docker compose logs embedder                                   # the index build
EMBED_ARGS='--ask "Any machine learning talks next week?"' docker compose run --rm --no-deps embedder   # retrieval from the shell
curl -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' \
  -d '{"question":"Any machine learning talks next week?"}' localhost:8000/ask
cd backend && uv run pytest tests/test_rag.py -q               # the flow against a fake gateway, no key
```

**One end-to-end retrieval example**, with the real embedding model:
[`evidence/ask-example.md`](evidence/ask-example.md) has two questions, the chunks
retrieval found for each with their cosine distances, the chat call's outcome, the
HTTP response the frontend receives, and the index the queries ran against. The
index build logs are `evidence/embedder.log` and `evidence/embedder-rerun.log`.

**What the example shows.** For *"Any machine learning or AI talks in the next two
weeks?"* retrieval returned, nearest first: the CS Colloquium at SEAS (Oct 29),
"Neural Network Scaling Limits: From Theory to Practice" (Oct 22), an author talk at
Sanders Theatre (Oct 29), "What We Learned Teaching Harvard Faculty to Build with AI"
(Nov 12), the PAI seminar on AI and the power grid (Oct 22) and "Human-in-the-Loop
robot learning" (Oct 30), at cosine distances 0.323 to 0.336. Five of the six are on
topic; the author talk is the kind of near miss a labelled question set would count.
The chunk that matched is printed under each, which is what the model would be given.
The chat step then failed with the gateway's 502 carrying Gemini's 429, because every
chat model on the key had reached its free-tier daily limit by then; `POST /ask`
returned that 502 unchanged, which is the designed behaviour (retries are the
gateway's, a 502 is final). The same commands with quota produce the answer and the
cited events; `backend/tests/test_rag.py` exercises that path against a fake gateway
whose embeddings are a bag of words, so the whole flow is checked in CI.

**Not yet measured.** Retrieval quality is a design claim until a labelled
question set exists; the plan (twenty questions, recall at six, run next to the
classifier eval in `backend/eval/`) is in the decision record.

## 5. Application

**Mock-up.** [`design/milestone1-mockup.png`](design/milestone1-mockup.png) is the
Milestone 1 mock-up: two phone screens, onboarding by category and a feed.
Building it moved the design a long way from there — to the web rather than a
phone, with no onboarding step, and with like / dislike / RSVP in place of
subscribing to organizations, because those are the signals a recommender can
learn from. [`frontend/DESIGN.md`](../../frontend/DESIGN.md) holds the wireframes
for every screen (sign in, Discover, the event panel, My list, the admin pages,
Ask) and the field list mapping each thing on screen to where its data comes
from. [`screenshots/feed.png`](screenshots/feed.png) is Discover with real scraped
events, images, tags and the filter bar; [`screenshots/rsvp.png`](screenshots/rsvp.png)
is My list after two events were marked, the saved state coming back from the backend.

**Working skeleton.** It is past a skeleton: every screen works against the real
backend. Sign up at http://localhost:5173, scroll Discover (search, type and tag
filters, By date, Jump to day), open an event, press I'm Going (a row appears in
`rsvps`), hide one with Not for me (an `interactions` row, and it leaves the
feed), check My list, ask a question on Ask, and, with `ADMIN_EMAILS` set, edit an
event under `/manage` and see the override survive the next extractor run. The
frontend never touches `fetch` outside `src/api.js`, which mirrors
`contracts/openapi.yaml`; `VITE_USE_MOCK=true` swaps in a local mock of the same
calls.

### What changed since Milestone 1

The Milestone 1 README proposed the architecture; building it changed several
decisions, each for a reason we hit in practice.

| Milestone 1 proposal | Now | Why |
|---|---|---|
| A message queue (Redis or RabbitMQ) between scrapers and LLM workers, with a dead-letter queue and autoscaled enrichment workers | Three one-shot jobs in sequence (extractor, enricher, embedder), as compose services locally and CronJobs on GKE; failures land in the run's `failed.json` and are re-runnable with `--targets` | A few hundred events a day is a job, not a stream. The queue was the most operationally expensive part of the design and bought nothing at this volume |
| "LLM APIs" for extraction, chosen per call | One gateway (`llm-service`) with an OpenAI-compatible interface and Gemini behind it; the model is a URL change, never a code change (decision 0001) | Keeps the key in one place, makes JSON enforcement and retries one implementation, and lets the chat model move to self-hosted vLLM later without touching callers |
| Helm or ArgoCD, Prometheus and Grafana, staging and prod | Plain manifests, one per service, and a shell script; `kubectl -n yardbird get pods` | The $50 credit and a four-person team: deploy, demonstrate, destroy. Observability is logs and the run summaries for now |
| Cloud Run or similar managed serving | GKE Autopilot and, for the GPU phase, Compute Engine | Harvard's org policy blocks public Cloud Run (`allUsers` bindings); verified empirically, recorded in decision 0001 |
| Notability scoring and priority surfacing as a core enrichment step | Deferred; what shipped is a fixed tag taxonomy (`contracts/taxonomy.json`, decision 0002) with rule tags plus a model classifier, and model-generated keywords for the recommender | A controlled vocabulary gives users filters today and the recommender clean features; notability needs user signals we only started collecting at Milestone 2 |
| A recommender trained on likes and dislikes | The signals are collected (`interactions`, `rsvps`); ranking is still soonest-first | The feed had to exist before anyone could like anything. Ranking is the next milestone |
| Embedding similarity for deduplication | Dedupe is rule-based in the extractor (series by title and venue, cross-source by title and start minute); embeddings went into RAG first | The duplicates we actually saw were exact repeats (one series, thirty listings) that rules catch for free; `POST /ask` was specified in the contract and needed the vectors |
| "Web app (framework TBD)" | React + Vite, JavaScript, plain CSS; a Luma-style dark feed with a side panel, multi-day events on their own page, an admin area, Ask | Decided in the first week so the contract (`openapi.yaml`, `EventCard`) could be fixed and five people could build in parallel |
| Not in the proposal | `contracts/` as the team's coordination point: schema, taxonomy, OpenAPI, fixtures, validated in CI | It is what let the extractor, backend and frontend be replaced one at a time while the stack kept running |
| Not in the proposal | The admin area: overrides that survive re-scrapes, hide, duplicates, manual events | Scraped data is wrong sometimes; someone has to be able to fix it without it being undone the next morning |

### Feedback from the Milestone 1 meeting, and what we did about it

| Feedback | What we did |
|---|---|
| RAG may not need embeddings: keyword matching can work better when the event embeddings all sit close together | Built the vector path because the milestone asks for it and `POST /ask` was already in the contract, but kept retrieval behind one function so a lexical or hybrid retriever can replace or join it. A lexical and vector hybrid, judged on a labelled question set, is the named next step in the RAG row of `CLAUDE.md` |
| Instagram cannot realistically be scraped; think about alternatives | Dropped it. The sources are the Harvard calendars that expose structured data (Localist, Trumba, ICS, JSON-LD) plus a few pages read through the model. `extractor/SOURCES.md` catalogues every site surveyed and why each is in or out. Images and emails as inputs stay on the roadmap |
| The team is well ahead of the curve | Used the room to go past the skeleton: the admin area, the tag taxonomy and classifier, the Kubernetes manifests and the RAG index all landed in this milestone |
| Use Kubernetes to deploy the service, not necessarily the LLM | That is the shape now. The cluster runs the app and a small gateway pod that calls Gemini; no model runs in the cluster. When the chat model is self-hosted it goes on a Compute Engine GPU VM, per decision 0001 |
| Hash event URLs as keys for de-duplication and change detection, but overwrite events, since one URL can carry several events | Done as described. The upsert key is (source, external id); the external id is the source's own id when it has one, otherwise the canonical URL plus the local start date, so a weekly series under one link gets one row per occurrence and a re-scrape overwrites the same row (`extractor/normalize.py`, `make_external_id`). Admin edits live in their own columns and survive the overwrite |
| Have Gemini write the scraping code, let the model diagnose failures such as new pop-ups, and bring a human in only when it cannot fix them | Not adopted yet. The parsers for structured sources are hand-written, the model reads only pages without structure, and failures land in each run's `failed.json` and the per-source table for a human to look at. That failure log is the hook for a model-driven repair loop later |

## Reproducing this page

```bash
git checkout milestone2
cp .env.example .env                      # set UPSTREAM_BASE_URL and UPSTREAM_API_KEY for the real model
docker compose down -v
GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up --build -d
docker compose logs -f embedder            # wait for the last one-shot to finish
docker compose ps -a; docker compose logs extractor enricher embedder
EMBED_ARGS='--ask "Any machine learning talks next week?"' docker compose run --rm --no-deps embedder
```

With a key, the first run reads every LLM source's listing pages and each new
event's own page at four seconds per model call (Gemini's free-tier pacing), so it
takes twenty to forty minutes; later runs reuse the cache and take about a minute.
Without a key the run takes about a minute and the LLM steps report stub mode.
