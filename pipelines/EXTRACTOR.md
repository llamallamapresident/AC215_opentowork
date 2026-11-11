# The extractor pipeline (`extractor_pipeline.py`)

The extractor's run as a Vertex AI pipeline: extract, gate, then publish and post.
It follows Daniel's recommender pipeline (`recommender_pipeline.py`, on the
`milestone3` branch until that is merged; this folder's `pyproject.toml`, `uv.lock`,
`.gitignore` and `.github/workflows/pipelines.yml` are identical to that branch's, so
the two merge cleanly) and works the same way: a compiled KFP spec, one container image for every step, a gate that
decides whether the run's output is used, and `submit` to start one run.

```
extract ──▶ gate ──▶ [passed] ──▶ publish
                              └─▶ [passed and backend_url given] ──▶ post
```

| Step | What it runs (in the extractor image, `/app/extractor`) | Output |
|---|---|---|
| extract | `python main.py --dry-run --report-dir <report>`: every target in `contracts/fixtures/targets.json`, read, validated, deduped and geocoded as in a normal run, but not posted | the run folder: `events.json`, `summary.json`, `accepted.jsonl`, `rejected.jsonl`, `failed.json` |
| gate | `python steps.py gate`: see below | `passed` (true/false) and `verdict.json` |
| publish | `python steps.py publish`: the run folder to `gs://<bucket>/extractor/runs/<pipeline job>/` and `.../latest/` | the files in GCS |
| post | `python main.py --post-file <report>/events.json` to `<backend_url>/api/v1/events/ingest` | the backend's ingest totals, in the step log |

**The gate** blocks a run that would put a bad night into the app. It fails when:

- fewer than `min_accepted` (20) events were accepted,
- more than `max_failed_share` (34%) of the targets failed outright,
- more than `max_rejected_share` (60%) of all candidates were rejected (the model or a site misbehaving across the board), or
- any record in `events.json` fails `event.schema.json` (the backend would refuse its whole batch).

Sources that `history.py` flags as broken (a sudden drop, or zero events) are listed in the verdict and do not block, unless `steps.py gate --block-on-anomalies`. Ingest only upserts, so a blocked run leaves the previous events in place.

**State between runs.** `CACHE_DIR` is on the bucket, through the Cloud Storage FUSE mount Vertex gives every step (`/gcs/<bucket>/extractor-cache`). Page snapshots, the model's cached answers, geocoded places and each source's run history persist, so an unchanged page is never sent to the model twice, and `history.py` can compare against the last run.

## Run it

Locally, the same steps in the same order with the same branch on the gate, in your extractor checkout (no Docker, no GCP):

```bash
cd pipelines && uv sync
uv run pytest -q                                             # the spec compiles to this graph (no GCP)
uv run python extractor_pipeline.py local                    # every target
uv run python extractor_pipeline.py local --only harvard_seas,harvard_library
uv run python extractor_pipeline.py local --backend-url http://localhost:8000   # also post when it passes
```

`local` runs the steps with `uv run python` in `extractor/` (or `EXTRACTOR_PYTHON`, a Python that has the extractor's dependencies), writes each run to `pipelines/build/local/<run>/` (`report/`, `verdict.json`) and publishes to `pipelines/build/local/published/`. It uses `LLM_BASE_URL` from the environment; with none, it runs `--structured-only`.

On Vertex AI:

```bash
uv run python extractor_pipeline.py compile                  # writes build/extractor_pipeline.yaml to inspect
uv run python extractor_pipeline.py submit \
    --bucket yardbird-ac215-pipelines \
    --service-account yardbird-pipelines@yardbird-ac215.iam.gserviceaccount.com \
    [--llm-base-url URL] [--backend-url URL] [--wait]
```

Pipeline parameters (`min_accepted`, `max_failed_share`, `max_rejected_share`, `llm_base_url`, `backend_url`) can also be changed per run in the Vertex console. Caching is off, so every submit reads the sites again; the extractor's own cache is what saves model calls.

Environment overrides, read when the spec is compiled: `GCP_PROJECT` (yardbird-ac215), `GCP_REGION` (us-central1), `EXTRACTOR_IMAGE` (the image every step runs; default `us-central1-docker.pkg.dev/yardbird-ac215/yardbird/extractor:latest`).

### What a Vertex step can reach

The cluster's Ingress deliberately exposes neither `POST /api/v1/events/ingest` (it has no credential yet, see `backend/app/main.py`) nor llm-service. A Vertex step runs outside the cluster, so by default:

- **No `--llm-base-url`:** extract runs `--structured-only`. The model's targets (`parse: llm`, currently HKS, Career Services, iLab and Harvard Art Museums) are skipped (named in the extract step's log); the platform API, feed and markup sources run in full. Event pages are read for their own markup and meta description only.
- **No `--backend-url`:** the run is gated and published to GCS, not posted. The cluster's daily CronJob (`k8s/50-extractor.yaml`) still posts.

Either becomes available with a URL the step can reach: llm-service or the backend behind an authenticated endpoint, or a private connection from Vertex to the cluster's VPC. That is an infra decision for the team, not a code change: both URLs are pipeline parameters already.

Geocoding needs no key: without `GEOCODING_API_KEY` in the step, places are looked up on OpenStreetMap, and the cache on the bucket keeps them.

## Build and push the image

From the repo root, after any change to `extractor/` or `contracts/`:

```bash
TAG=$(git rev-parse --short HEAD)
REGISTRY=us-central1-docker.pkg.dev/yardbird-ac215/yardbird
docker build -f extractor/Dockerfile --platform linux/amd64 --build-arg GIT_COMMIT=$TAG \
    -t $REGISTRY/extractor:$TAG -t $REGISTRY/extractor:latest .
docker push $REGISTRY/extractor:$TAG && docker push $REGISTRY/extractor:latest
```

The image includes Chromium for `fetch: playwright` targets (`INSTALL_PLAYWRIGHT=true`, the default). To pin a run to one image, set `EXTRACTOR_IMAGE=$REGISTRY/extractor:$TAG` before `submit`.

## One-time setup

The recommender pipeline's bucket, service account and roles (its README on `milestone3`): a bucket (`gs://yardbird-ac215-pipelines`), and a service account with `roles/aiplatform.user` on the project, `roles/storage.objectAdmin` on the bucket and `roles/artifactregistry.reader` on the `yardbird` repository. The extractor needs nothing more: no secret, since it holds no model key. Its files go under `gs://<bucket>/extractor/` and `gs://<bucket>/extractor-cache/`.

## Cost

A small per-run Vertex Pipelines charge, one 2-CPU step for a few minutes (longer on a first run, which reads every event page), three small steps, and a few MB in the bucket. With an LLM URL, model calls cost what a normal run's do; unchanged pages cost nothing. Nothing runs on a schedule; a run happens only when someone submits one.
