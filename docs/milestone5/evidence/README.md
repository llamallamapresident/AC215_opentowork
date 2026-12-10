# Evidence from the running deployment

Logs and screenshots captured from the cluster on 2026-12-10 (America/New_York evening of
Dec 9), with yardbirdcampus.com live over HTTPS, quoted by the Milestone 5 documents.

## Kubernetes and scaling

| File | What it shows |
|---|---|
| `scaling-20261209-2321.log` | Scaling run 1: the backend under load at one pod, scaled to three with `kubectl scale` and back, then the autoscaler adding pods under load (to 4) and removing them after. It also caught a real fault: Postgres, at a 100m CPU request, was starved by four busy backend pods, failed its 1 s liveness probe and was restarted mid-load (420 errors in 30 s). Fixed in `k8s/10-postgres.yaml` ([kubernetes.md](../kubernetes.md#the-recorded-runs)) |
| `scaling-20261209-2334.log` | Scaling run 2, after the fix: one pod 11.2 req/s, three pods 15.0 req/s (+34%) with the median 43% lower, no errors; then the autoscaler 1 → 4 under load and 4 → 3 → 2 → 1 after it, 2 server-side errors in about 2,770 requests |
| `gke-autoscaler-run2.png` | The GKE console during run 2's load: the HorizontalPodAutoscaler active, 4 of 4 pods, min 1, max 4 |
| `gke-autoscaler-4-pods.jpg` | The GKE console during run 1's load: the autoscaler at 4 of 4 pods, CPU at 578% of the 60% target |
| `gke-backend-both-runs.png` | The backend Deployment's last hour in the GKE console: CPU, memory and disk, with a spike for each scaling run (about 11:25 and 11:40 PM) and back to one pod after |
| `gke-workloads.png` | Every workload in the `yardbird` namespace healthy (Deployments, the StatefulSet, the CronJobs), the backend at 4/4 under run 2's load |
| `hpa-during-data-pass.log` | The autoscaler acting on its own before any load test: the first data pass kept the backend busy and it went 1 → 3 → 2 (`describe hpa`, with the reason for each rescale) |

Made by `./k8s/load/scale-demo.sh` (with `YARDBIRD_EMAIL`/`YARDBIRD_PASSWORD` of a real
account; the load only reads) and screenshots of the GKE console.

## CI/CD

| File | What it shows |
|---|---|
| `deploy-run.png` | The deploy run of the #46 merge (2026-12-10, 7 min): every test job green, the ML gate skipped because no ranking code changed, then build, push and roll out to the live cluster |
| `deploy-run.log` | That run's deploy job: the cluster RUNNING, `deploy-gke.sh apply` (new images tagged `6f178a4`, the Ingress kept on the static IP and the domain), `rollout` waiting for each Deployment, `/health` through https://yardbirdcampus.com, `Deployed 6f178a4` |
| `ml-pipeline-run.png` | The deploy run of the #45 merge: every test job and the Vertex AI pipeline job (8 min 57 s) green, then the deploy job, which found no cluster that day and stopped green, as designed |

## ML workflow

| File | What it shows |
|---|---|
| `vertex-pipeline-graph.png` | The Vertex AI console: `simulate and train` → `evaluate and gate` → `gate passed`, 4 of 4 steps, the run's parameters (`min_lift 0.1`) |
| `ml-gate-verdict.json` | That run's verdict as CI read it: `beats_population` 0.385 (bar 0.10), `beats_chronological` 1.75, `fit_no_worse_than_priors` AUC 0.767 (bar 0.754), `totals_rebuild` 2e-14, all passed |
| `data-pass.log` | The first data pass on the fresh cluster, the four CronJobs run once by hand in their nightly order: the extractor (219 new events from 14 calendars), the classifier, the embedder (244 chunks) and the ranker |
| `ranker-nightly.log` | The nightly pass's retraining decision: `"trained": false, "reason": "too_few_pairs"`, the priors kept. With no students yet there is nothing to fit, and the gate declines rather than deploying a model fit on nothing |
| `models.txt` | The model registry after that pass (`python -m app.ranking --models`): empty, because a fit is recorded only once one is trained. `backend/tests/test_retrain.py` exercises the deployed, rejected and rollback paths on planted data |

The cluster exists only around demos, so these are captured while it is up (see
[the checklist](../README.md#bringing-the-cluster-up-for-the-demo)).
