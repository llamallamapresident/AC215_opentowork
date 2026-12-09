# pipelines/

**At a glance**

| | |
|---|---|
| **What it is** | Vertex AI pipeline definitions: train, gate and publish the engagement model; the extractor pipeline |
| **Run it** | `uv run python recommender_pipeline.py submit --bucket <bucket> --service-account <sa>` (`compile` writes the spec only); in CI, `.github/workflows/ml-pipeline.yml` on every change to the ranking that reaches `main` |
| **Code** | `recommender_pipeline.py`, `extractor_pipeline.py` ([`EXTRACTOR.md`](EXTRACTOR.md)) |
| **Configuration** | Command-line flags; the one-time setup (bucket, service account, W&B secret) is below |
| **Tests** | `uv run pytest -q` (the specs compile to the expected graphs; no GCP) |
| **Container** | None of its own: the steps run the synthetic and extractor images |

Vertex AI pipeline definitions. One so far: **`yardbird-recommender`**, the
recommender's training and evaluation workflow.

```
simulate and train  ->  evaluate and gate  ->  [gate passed]  ->  publish
```

| Step | What it does | Output |
|---|---|---|
| simulate and train | Synthetic users with known tastes browse for 30 days on 8 campuses while the real recommender code ranks their feeds and refits the engagement model nightly, as `app.ranking --offline` does in production (`synthetic/`) | `results.json`, `report.md`, the charts |
| evaluate and gate | The checks in `synthetic/synth/evaluate.py`: the personalized feed beats the crowd feed by at least `min_lift` (10%) and beats the chronological feed, the refit's AUC is no worse than the priors', the stored totals equal a rebuild. Logs the run, its daily curves and the verdict to W&B | `passed` (true/false), the verdict JSON |
| publish | Runs only when the gate passed: copies the results to `gs://<bucket>/synthetic/runs/<pipeline job>/` and `.../latest/` | the files in GCS |

Every step runs the same `python -m synth ...` command a laptop does, in the
synthetic image (`synthetic/Dockerfile`). The workflow is offline: it reads and
writes nothing the app uses. Production refits the engagement model nightly from
real signals, behind its own held-out gate (`k8s/58-ranker.yaml`); this pipeline is
where a change to the ranking is measured against known truth before it ships, and
since Milestone 5 a change that fails it does not ship (`deploy.yml`). Synthetic users check
the design, not the weights: a fit on simulated behaviour mostly recovers the
simulator's own assumptions, so the published weights are evidence, never
loaded by the backend.

## Run it

```bash
cd pipelines && uv sync
uv run pytest -q                                              # the spec compiles to this graph (no GCP)
uv run python recommender_pipeline.py compile                 # writes recommender_pipeline.yaml to inspect
uv run python recommender_pipeline.py submit \
    --bucket yardbird-ac215-pipelines \
    --service-account yardbird-pipelines@yardbird-ac215.iam.gserviceaccount.com \
    [--quick] [--wait]
```

`--quick` is the CI size (24 users, 10 days, 2 campuses), for checking the
plumbing in a few minutes. The full size is the committed report's (200 users,
600 events, 30 days, 8 campuses), on an 8-CPU step. Pipeline parameters
(`users`, `events`, `days`, `seed`, `seeds`, `min_lift`) can also be changed per
run in the Vertex console. Caching is off, so every submit simulates again.

Each run leaves: the run graph and each step's logs in the Vertex AI console
(Pipelines, region `us-central1`), the step outputs under
`gs://<bucket>/pipeline-root/`, a W&B run in `dwang22-harvard-university/yardbird`
(job type `pipeline`, with `gate/*` in its summary), and, if it passed, the
published copy under `gs://<bucket>/synthetic/`.

Environment overrides: `GCP_PROJECT` (yardbird-ac215), `GCP_REGION`
(us-central1), `SYNTH_IMAGE` (the image every step runs), `WANDB_API_KEY_SECRET`,
`WANDB_ENTITY`, `WANDB_PROJECT`. They are read when the spec is compiled.

### The gate's verdict, for CI

The run succeeds whether or not the gate passes (a failed gate only skips publish), so
`submit` can read the verdict back from the finished run:

```bash
uv run python recommender_pipeline.py submit --bucket ... --service-account ... --quick \
    --verdict-out verdict.json --require-pass
```

Both flags wait for the run. `--verdict-out` writes `{"passed", "pipeline_state", "job",
"console", "verdict"}`, the last being the evaluate step's checks; `--require-pass` exits
3 unless the run succeeded and its publish task ran and succeeded (which happens only
behind `passed == "true"`), failing closed on anything else (`gate_result`,
`tests/test_gate_result.py`).

## Automated: every change to the ranking

`.github/workflows/ml-pipeline.yml` runs the pipeline at a commit: its tests, the
synthetic image built and pushed at that commit (`SYNTH_IMAGE`), one quick run waited
for, the verdict in the run summary, and on a pass the image tagged `:latest`.
`deploy.yml` calls it whenever a push to `main` touches `recommender/`, `synthetic/` or
`pipelines/`, and deploys the commit only if it passed; **Actions → ml-pipeline → Run
workflow** starts one by hand (quick or full). It signs in to Google Cloud through
Workload Identity Federation as `github-deploy` (`./k8s/deploy-gke.sh github-iam`), which
may act as `yardbird-pipelines` and use the bucket. The metrics and thresholds:
[`docs/milestone5/ml-workflow.md`](../docs/milestone5/ml-workflow.md).

## Build and push the image

From the repo root, after any change to `synthetic/` or `recommender/`:

```bash
TAG=$(git rev-parse --short HEAD)
REGISTRY=us-central1-docker.pkg.dev/yardbird-ac215/yardbird
docker build -f synthetic/Dockerfile --platform linux/amd64 --build-arg GIT_COMMIT=$TAG \
    -t $REGISTRY/synthetic:$TAG -t $REGISTRY/synthetic:latest .
docker push $REGISTRY/synthetic:$TAG && docker push $REGISTRY/synthetic:latest
```

`--platform linux/amd64` matters on an Apple Silicon laptop: Vertex runs amd64.
To pin a run to one image rather than `latest`, set
`SYNTH_IMAGE=$REGISTRY/synthetic:$TAG` before `submit`.

## One-time setup

Done once per project, by an owner. Every name below is the default the script
and this README assume.

```bash
PROJECT=yardbird-ac215
SA=yardbird-pipelines@$PROJECT.iam.gserviceaccount.com

# The bucket: the pipeline root and the published results.
gcloud storage buckets create gs://$PROJECT-pipelines --location=us-central1 --uniform-bucket-level-access

# The identity the steps run as, and what it may touch.
gcloud iam service-accounts create yardbird-pipelines --display-name="Vertex AI pipelines"
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/aiplatform.user
gcloud storage buckets add-iam-policy-binding gs://$PROJECT-pipelines --member=serviceAccount:$SA --role=roles/storage.objectAdmin
gcloud artifacts repositories add-iam-policy-binding yardbird --location=us-central1 \
    --member=serviceAccount:$SA --role=roles/artifactregistry.reader

# The W&B key, read by the evaluate step at run time; never a pipeline parameter.
gcloud services enable secretmanager.googleapis.com
printf %s "$WANDB_API_KEY" | gcloud secrets create wandb-api-key --data-file=- --replication-policy=automatic
gcloud secrets add-iam-policy-binding wandb-api-key --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor
```

Whoever submits needs `roles/iam.serviceAccountUser` on that service account
(owners have it).

## Cost

Each run is billed to the project (the course credit): a small per-run
Vertex Pipelines charge plus the steps' compute (one 8-CPU step for the
simulation, minutes long, and two small ones), and a few MB in the bucket.
Nothing runs on a schedule; a run happens when someone submits one or a change to the
ranking reaches `main` (a quick run: a few minutes of compute).
