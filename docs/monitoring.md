# Monitoring: what is watched, and where to look

Yardbird runs on GKE Autopilot (`k8s/`). Everything a container writes to
stdout or stderr goes to **Cloud Logging** with no agent to install, and the
cluster keeps a few finished pods per CronJob for `kubectl logs`. The model
work outside the cluster (the Vertex AI pipeline, `pipelines/`) logs to
Cloud Logging too and records each run in Weights & Biases.

## What is monitored

| Signal | Written by | What it answers |
|---|---|---|
| One structured line per request | backend, `app/requestlog.py` | Which routes are called, how often they fail, how long they take. JSON with `severity`, `route` (the template, never the raw path), `status`, `latency_ms` and `httpRequest`; no ids, query strings or tokens. 5xx are ERROR, 4xx WARNING. Successful `/health` probes are skipped |
| Startup versions | backend | `data versions: git_commit=... schema_revision=... taxonomy_version=...`: which code and schema a pod is serving (`docs/data-versioning.md`) |
| Gateway retries and failures | llm-service | Upstream retries, responses that failed schema validation, health problems, Vertex or AI Studio mode at startup |
| Readiness and liveness | Kubernetes probes on `/health` (backend, llm-service) | The backend's `/health` checks the database, so a backend that cannot reach Postgres is taken out of rotation and restarted |
| Nightly job summaries | extractor (07:00), enricher (07:30), embedder (07:45), ranker (07:55 UTC) | Each CronJob ends by printing a JSON summary: events new/updated/rejected per source, classifications and model calls, chunks embedded, the engagement refit (n, AUC) and rebuilt totals. Failed extractor targets are listed in the run's `failed.json` |
| Extractor anomaly flags | extractor, `history.py` | A source whose event count drops, whose rejections spike, which fails or changes parse method, against the median of its past runs: a log warning and `anomalies` in `summary.json` |
| Ranking totals invariant | `python -m app.ranking --check` | Stored per-user totals against a rebuild from raw signals; exit 1 on a mismatch |
| Pipeline runs | Vertex AI Pipelines, `pipelines/` | Each step's status and logs; the gate's verdict (`passed`, and each check) |
| Experiment history | Weights & Biases, `dwang22-harvard-university/yardbird` | Every simulation's settings, daily curves, the engagement fit and the gate, comparable across runs |

## How to look

**Cloud Logging (Logs Explorer).** Console → Logging → Logs Explorer, project
`yardbird-ac215`. Paste a query:

```
# Every backend request line
resource.type="k8s_container"
resource.labels.namespace_name="yardbird"
resource.labels.container_name="backend"
jsonPayload.route:*

# Server errors only
resource.type="k8s_container"
resource.labels.namespace_name="yardbird"
resource.labels.container_name="backend"
jsonPayload.status>=500

# Slow requests (over a second), e.g. /ask waiting on the model
resource.type="k8s_container"
resource.labels.namespace_name="yardbird"
jsonPayload.latency_ms>1000

# The gateway: retries and failures
resource.type="k8s_container"
resource.labels.namespace_name="yardbird"
resource.labels.container_name="llm-service"
severity>=WARNING

# A nightly job's summary (container_name: extractor, enricher, embedder, ranker)
resource.type="k8s_container"
resource.labels.namespace_name="yardbird"
resource.labels.container_name="enricher"
```

Save the ones you use (Save query) so the team shares them. The request lines'
fields (`route`, `status`, `latency_ms`) appear under `jsonPayload` and can be
added as columns or turned into a log-based metric later.

**From a terminal.**

```bash
kubectl -n yardbird logs deploy/backend --since=1h | grep '"route"'
kubectl -n yardbird logs deploy/llm-service --since=1h
kubectl -n yardbird get jobs                                   # the last runs of each CronJob
kubectl -n yardbird logs job/<job-name>                        # one run's output, summary last
gcloud logging read 'resource.type="k8s_container" AND resource.labels.container_name="backend" AND jsonPayload.status>=500' \
    --project yardbird-ac215 --freshness 1d --limit 50
```

**Locally**, the same lines are in `docker compose logs backend` (and
`llm-service`, `extractor`, `enricher`, `embedder`, `ranker`).

**The pipeline.** Console → Vertex AI → Pipelines (region `us-central1`): each
run's graph, each step's status, and a Logs link per step. The run's verdict is
also in its W&B run summary (`gate/passed`, `gate/<check>`).

**W&B.** https://wandb.ai/dwang22-harvard-university/yardbird: the runs table
(lift over the crowd feed, fit AUC, gate), each run's daily hit-rate curves and
charts, and the results files as artifacts.

## What is not monitored, and why

No dashboards or alert policies yet. The cluster is brought up for demos and torn
down between them to save the course credit, so an uptime alert would fire on
every teardown, and at a few requests a day a dashboard has little to show. The
request lines are structured so that log-based metrics (5xx rate, latency per
route) and an uptime check on `/health` can be added in the console without a
code change once the app stays up.
