# Milestone 3: integration and deployment

Yardbird, AC215. This page maps the Milestone 3 deliverables to what is in the
repository. Everything described here is on the `milestone3` branch; commands
assume the repo root.

Yardbird is mostly an LLM system: Gemini, reached through our gateway
(`llm-service`), extracts events from pages, classifies them and answers
questions over them (RAG). The model we train ourselves is the recommender's
**engagement model** (`recommender/recommender/engagement.py`): a logistic
regression that turns implicit signals (how long a card was read, panel opens,
link clicks, passes) into the probability that a user would heart or RSVP to an
event. Production refits it nightly from real signals once there are at least
300 user-event pairs; until then its hand-set priors are the model. The training
workflow below runs it on a synthetic population with known tastes, which is
where a change to the ranking is measured before it ships.

| Deliverable | Where |
|---|---|
| 1. Experiment tracking (W&B) | [below](#1-experiment-tracking), `synthetic/synth/tracking.py`, project `dwang22-harvard-university/yardbird` |
| 1. Training: what is trained, where, and why no GPU | [below](#training) |
| 2. Deployment | [below](#2-deployment), `k8s/`, `k8s/README.md`, `k8s/deploy-gke.sh` |
| 3. ML workflow on Vertex AI Pipelines | [below](#3-ml-workflow-vertex-ai-pipelines), `pipelines/`, `synthetic/synth/evaluate.py`, `synthetic/Dockerfile` |
| 4. Production monitoring | [below](#4-monitoring), [`docs/monitoring.md`](../monitoring.md), `backend/app/requestlog.py` |
| 5. Working API | [below](#5-working-api), `contracts/openapi.yaml`, `backend/tests/` |
| Evidence of a running system | [`screenshots/`](screenshots/) |

## Changes since Milestone 2

| Area | What changed |
|---|---|
| Recommender | The feed is ranked (Pecking Order, `recommender/`, decisions 0006 and 0007): per-user tag tastes shrunk toward the crowd, implicit signals through the engagement model, a nightly refit (`app.ranking --offline`, the `ranker` CronJob), exploration slots, and a reason on every card. Scout: one model call over a user's questionnaire and the upcoming events picks a few events a day with a reason each (`/me/profile`, `/me/picks`) |
| Evaluation of the recommender | `synthetic/`: archetype users simulated against the real recommender code, measuring personalized ranking against random, chronological and crowd feeds on eight campuses (`synthetic/results/report.md`) |
| RAG | Postgres full-text search and a hybrid next to vector retrieval, measured on 33 labelled questions (vector recall@6 95%, full-text 68%, hybrid 90%; `backend/eval/RETRIEVAL_REPORT.md`, decision 0005) |
| Model serving | Gemini through Vertex AI by default, billed to the course credit, with Workload Identity on GKE (decision 0004); local runs cache model answers (`.cache/`) |
| Extractor | `--discover` proposes a target for a new site and `--heal` a fix for a broken one; every run is compared to the source's history and anomalies are flagged |
| App | A questionnaire for new accounts, the Discover deck (one card at a time) as the landing page, Catalog, Settings with a light theme, `/feed` paging by cursor |
| **New for this milestone** | W&B tracking for the training runs; the `yardbird-recommender` pipeline on Vertex AI; one structured log line per backend request, and backend log lines that reach Cloud Logging at all (they were dropped before); `docs/monitoring.md`; this page |

## 1. Experiment tracking

Every run of the synthetic population can log to Weights & Biases
(`synthetic/synth/tracking.py`). One run records:

- **config**: users, events, days, campuses (seeds), the engagement priors, the
  variety weight, the git commit, and whether it ran locally or on Vertex;
- **history**: per simulated day, the top-ten hit rate and engagement of every
  ranking method (random, chronological, crowd, personalized, oracle) and the
  interest-shift scenario's curve;
- **summary**: each method's headline, the lift of personalized over the crowd
  and chronological feeds, the engagement fit (pairs, AUC next to the priors'
  AUC on the same pairs, weights), the adaptation days, the rebuild invariant,
  and, from the pipeline, the gate's verdict;
- **files**: `results.json`, `report.md` and the charts as a versioned artifact.

Tracking is off unless a key is present, so CI and anyone without an account run
exactly as before.

```bash
cd synthetic
uv sync --extra tracking
uv run --env-file ../.env python -m synth simulate          # WANDB_API_KEY in the repo-root .env
uv run --env-file ../.env python -m synth simulate --quick  # CI size, seconds
```

Runs: https://wandb.ai/dwang22-harvard-university/yardbird. The seeds are fixed,
so a run with the same settings and commit reproduces the same numbers.

### Training

What is trained is the engagement model's seven weights, by gradient-descent
logistic regression pulled toward the hand-set priors (`engagement.fit`), with
its AUC reported next to the priors' AUC. It trains in two places:

| Where | Data | When |
|---|---|---|
| Production: `python -m app.ranking --offline` (`k8s/58-ranker.yaml`, 07:55 UTC) | real signals from `POST /signals`, once 300 user-event pairs exist | nightly |
| The pipeline's simulate step, on Vertex AI | the synthetic population's signals | on demand |

The model has seven features and fits in well under a second on one CPU, so
there is no GPU or multi-GPU setup: there is nothing for one to speed up. The
pipeline's training step runs on Vertex AI as a pipeline step (an 8-CPU
container), which is our serverless training run.

What synthetic training does and does not show: the simulated users behave by
rules we wrote, so a fit on them mostly recovers those rules. It shows that the
training and evaluation loop works end to end and that the ranking design
learns a known taste; the weights production uses will come from real users.
In the committed full-size run the refit's AUC is 0.778 against the priors'
0.774.

## 2. Deployment

The whole app runs on **GKE Autopilot** (cluster `yardbird`, `us-east1`), images
in Artifact Registry (`us-central1-docker.pkg.dev/yardbird-ac215/yardbird`). One
manifest per service in `k8s/`: Postgres with pgvector (StatefulSet), the
gateway, the backend (migrations in an initContainer), the frontend, the four
nightly CronJobs, and one Ingress with a public address that sends `/auth`,
`/feed`, `/events`, `/me`, `/admin`, `/tags`, `/ask`, `/signals` and `/health`
to the backend and the rest to the frontend.

```bash
./k8s/deploy-gke.sh vertex-iam    # once: lets llm-service call Vertex AI through Workload Identity
./k8s/deploy-gke.sh build         # build and push every image, tagged with the commit
./k8s/deploy-gke.sh apply         # apply the manifests
./k8s/deploy-gke.sh url           # the public address
./k8s/deploy-gke.sh destroy       # tear the cluster down (it costs about $1-1.50 a day)
```

One-time project setup, secrets (`k8s/SECRETS.md`) and redeploying are in
[`k8s/README.md`](../../k8s/README.md).

Why GKE rather than Cloud Run: the app is not one model endpoint but a
database, the API, a gateway that holds the model credentials and four
scheduled jobs that run next to each other, which one cluster provides, and our
Milestone 1 feedback recommended Kubernetes for the deployment. (When the
deployment was planned, in October, the project's organisation policy also
blocked public Cloud Run; as of 9 November that restriction is no longer in
effect, see decision [0001](../decisions/0001-llm-serving.md).)

## 3. ML workflow: Vertex AI Pipelines

`pipelines/recommender_pipeline.py` defines **`yardbird-recommender`**:

```
simulate and train  ->  evaluate and gate  ->  [gate passed]  ->  publish
```

| Step | Does | Output |
|---|---|---|
| simulate and train | 200 synthetic users on each of 8 campuses browse for 30 days; the real recommender ranks their feeds and refits the engagement model every few days, as production does nightly | `results.json`, `report.md`, charts |
| evaluate and gate | `synthetic/synth/evaluate.py`: personalized beats the crowd feed by at least 10% and beats the chronological feed; the refit's AUC is no worse than the priors'; stored totals equal a rebuild. Logs the run and the verdict to W&B | `passed`, the verdict |
| publish | only when the gate passed: copies the results to `gs://yardbird-ac215-pipelines/synthetic/runs/<job>/` and `.../latest/` | files in GCS |

Each step is a container step in the synthetic image (`synthetic/Dockerfile`)
running the same `python -m synth` command a laptop runs. The W&B key is read at
run time from Secret Manager; it is never a pipeline parameter.

```bash
cd pipelines && uv sync
uv run pytest -q                       # the spec compiles to this graph
uv run python recommender_pipeline.py submit \
    --bucket yardbird-ac215-pipelines \
    --service-account yardbird-pipelines@yardbird-ac215.iam.gserviceaccount.com [--quick]
```

Building and pushing the image, and the one-time setup (bucket, service account,
secret), are in [`pipelines/README.md`](../../pipelines/README.md).

The workflow is offline by design: it reads and writes nothing the app uses. The
app's own nightly chain (extract → classify → embed → refit, `k8s/5*.yaml`) stays
on GKE next to the database it writes.

A second pipeline, **`yardbird-extractor`** (`pipelines/extractor_pipeline.py`,
[`pipelines/EXTRACTOR.md`](../../pipelines/EXTRACTOR.md)), runs the extractor the
same way: extract every target without posting, a gate (enough accepted events,
few failed targets and rejections, every record valid against the schema),
publish the run to `gs://yardbird-ac215-pipelines/extractor/`, and post to the
backend only when a backend URL is given, since Vertex steps cannot reach ingest
on the cluster. It has been run locally with the same steps and branch
(`extractor_pipeline.py local`); the extractor CronJob still feeds the deployed app.

## 4. Monitoring

What is watched, the Logs Explorer queries and the terminal commands are in
[`docs/monitoring.md`](../monitoring.md). In short: the backend writes one JSON
line per request (route template, status, latency; no ids, search text or
tokens), which Cloud Logging stores as a structured entry; the gateway logs
retries and failures; Kubernetes probes `/health`, which checks the database;
every nightly job ends with a JSON summary; the extractor flags sources whose
counts drop; pipeline runs and their verdicts are in Vertex AI and W&B.

## 5. Working API

The backend implements `contracts/openapi.yaml` (25 paths, linted in CI). The
routes that serve model output:

| Route | Model behind it |
|---|---|
| `GET /feed` (`sort=recommended`, the default) | Pecking Order with the engagement model; each card carries `reasons` |
| `POST /signals` | Records the implicit signals the engagement model learns from |
| `POST /me/picks` | Scout: one Gemini call over the user's profile and upcoming events |
| `POST /ask` | RAG: retrieval over pgvector or full-text, one Gemini call that cites events |
| tags on every card, `POST /admin/events/{id}/retag` | The classifier (Gemini, constrained to the taxonomy) |

Every route but `/health`, `/auth/*` and ingest needs a bearer token. Against the
deployed app replace `localhost:8000` with the address from `deploy-gke.sh url`.

```bash
# Sign up (or log in) and keep the token
TOKEN=$(curl -s -H 'Content-Type: application/json' -d '{"email":"you@college.edu","password":"a-long-password"}' \
  localhost:8000/auth/register | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')

# The ranked feed: EventCards, each with reason and reasons
curl -s -H "Authorization: Bearer $TOKEN" 'localhost:8000/feed?sort=recommended'

# Report implicit signals (what the engagement model learns from)
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"signals":[{"event_id":1,"kind":"dwell","ms":5200,"surface":"deck","position":0}]}' localhost:8000/signals   # 204

# Scout reads the questionnaire's answers, so a new account saves a profile first (/me/picks is 422 without one)
curl -s -X PUT -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"interests":["machine learning"]}' localhost:8000/me/profile

# Scout's picks for today: {"picks":[{"event":{...},"reason":"..."}], "requested", "candidates", "generated_at"}
curl -s -X POST -H "Authorization: Bearer $TOKEN" localhost:8000/me/picks

# Ask: {"answer":"...", "events":[EventCard, ...]}
curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"Any machine learning talks next week?"}' localhost:8000/ask
```

`/ask` and `/me/picks` answer 503 while llm-service has no Google credentials
(stub mode), and `/me/picks` answers 422 until the account has a profile. Request and response schemas are in `contracts/openapi.yaml`.

**Tests.** The backend suite runs against a real Postgres with pgvector in CI
(`backend.yml`): auth, admin, RSVPs, tags, the classifier with a mocked gateway,
the whole RAG flow against a fake gateway, ranking, signals, Scout, feed paging
and the request log. The recommender (`recommender.yml`), the synthetic
population (`synthetic.yml`), the gateway, the extractor, the frontend and the
pipeline spec (`pipelines.yml`) have their own suites, and the contracts are
validated on every push.

## Evidence

Screenshots are in [`screenshots/`](screenshots/): a W&B run, a pipeline run on
Vertex AI, the deployed app answering a request, and the request lines in Cloud
Logging.
