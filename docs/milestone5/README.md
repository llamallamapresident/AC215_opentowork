# Milestone 5: Deployment, CI/CD and the ML workflow

Yardbird runs on Kubernetes (GKE Autopilot), scales its API with load, and every merge
to `main` is tested and then deployed to the cluster by GitHub Actions. The recommender
retrains by itself in two loops: nightly on new interactions, and on Vertex AI whenever
its code changes. Each loop has a gate, so a model that misses its thresholds is never
deployed.

| Milestone 5 asks for | Where it is |
|---|---|
| **1. Kubernetes deployment** | [`k8s/`](../../k8s) (one manifest per service, the Ingress, the CronJobs) deployed by [`k8s/deploy-gke.sh`](../../k8s/deploy-gke.sh); a real domain with HTTPS (`deploy-gke.sh domain`). [kubernetes.md](kubernetes.md) |
| Scaling up and down with load, with the commands and logs | The backend's autoscaler ([`k8s/35-backend-autoscaler.yaml`](../../k8s/35-backend-autoscaler.yaml), 1 to 4 pods by CPU), manual `kubectl scale`, a read-only load generator ([`k8s/load/`](../../k8s/load)) and a recorded run of both. [kubernetes.md § Scaling](kubernetes.md#scaling) and its log in [evidence/](evidence/) |
| **2. CI/CD with GitHub Actions** | [`.github/workflows/`](../../.github/workflows). [cicd.md](cicd.md) |
| Unit tests for every container | One workflow per container: backend, frontend, llm-service, extractor, crawler, synthetic (and the recommender package, the pipelines). [cicd.md § Every container](cicd.md#unit-tests-for-every-container) |
| Integration tests of the API on every pull request | `backend.yml` (every route through FastAPI against a real Postgres) and `e2e.yml` (the whole stack over HTTP and in a browser), both on `pull_request`. [cicd.md § Pull requests](cicd.md#on-every-pull-request) |
| Deploy to the cluster when a change merges into `main` | [`deploy.yml`](../../.github/workflows/deploy.yml): the tests, then (if the ranking changed) the ML gate, then build, push, apply, roll out and check `/health`, with the rollout undone on failure. [cicd.md § Merging](cicd.md#on-every-merge-to-main-deployyml), and a recorded run that deployed to the live cluster: [`evidence/deploy-run.png`](evidence/deploy-run.png) |
| Coverage of at least 70% of lines on the API and backend, and what is not tested | Backend **95%** and llm-service **93%**, both failing CI under 70%. Every module and every untested function is listed in [coverage.md](coverage.md), and each CI run lists them again |
| **3. ML workflow** | [ml-workflow.md](ml-workflow.md) |
| Preprocessing, training and evaluation in the pipeline | Nightly: the pairs cut at the decision → features → split → fit → held-out evaluation ([`backend/app/ranking.py` `retrain`](../../backend/app/ranking.py)). Vertex AI: simulate and train → evaluate and gate → publish ([`pipelines/recommender_pipeline.py`](../../pipelines/recommender_pipeline.py)) |
| Automated retraining and deployment on new data or code changes | New data: the nightly `ranker` CronJob retrains when the pairs changed and deploys the model if it passes. Code changes: `deploy.yml` runs the Vertex pipeline when `recommender/`, `synthetic/` or `pipelines/` changed, and deploys only if its gate passed |
| Only models that meet thresholds are deployed, with the metrics and thresholds | Two gates, every threshold with its reason: [ml-workflow.md § The nightly gate](ml-workflow.md#the-nightly-gate) and [§ The pipeline's gate](ml-workflow.md#the-pipelines-gate). Every nightly fit is recorded, deployed or rejected, in `engagement_models`, with a rollback command |

## What changed in this milestone

| Area | Change |
|---|---|
| ML | The nightly refit is now a gated workflow: a hash-chosen fifth of the pairs held out, the fit compared on them with the serving weights and the priors (AUC and log loss), deployed only when every check passes; a model registry (migration 0025), `--models` and `--rollback` ([`recommender/recommender/engagement.py`](../../recommender/recommender/engagement.py) `validate`, `ranking.retrain`) |
| ML | The Vertex pipeline reports its gate to CI (`submit --verdict-out --require-pass`), and `ml-pipeline.yml` runs it at the pushed commit |
| CI/CD | `deploy.yml` (tests → ML gate → build → apply → rollout with undo); the test workflows are reusable, so `main` runs them once, inside the deploy; keyless Google Cloud access through Workload Identity Federation (`deploy-gke.sh github-iam`) |
| CI/CD | Coverage gates at 70% (backend; llm-service newly measured); a coverage-gaps report in each run; `k8s.yml` checks the manifests and scripts without a cluster |
| Kubernetes | The backend autoscales (1 to 4 pods), migrations take a Postgres advisory lock so several pods never race, deploys keep every serving pod until its replacement is ready, the migration container has resource requests (it was sizing every backend pod at Autopilot's 2 GiB default) |
| Kubernetes | `deploy-gke.sh` gained `cluster`, `github-iam`, `rollout` and `domain` (a domain of our own with a Google-managed certificate, replacing the quick tunnel) |
| Tests | 584 backend tests (new: the gated retraining, the real SMTP mailer, now 98% covered, and the coverage tool), 7 new gate tests in the recommender, 7 for the pipeline's verdict, 20 for the manifests, the deploy script and the load generator |

## Bringing the cluster up for the demo

The cluster is torn down between demos to save the course credit; the static IP
(`yardbird-ip`, 136.82.51.33) is kept so the domain never has to move.

```bash
gcloud auth login && gcloud config set project yardbird-ac215
./k8s/deploy-gke.sh cluster                         # the Autopilot cluster (about 10 min)
kubectl apply -f k8s/00-namespace.yaml              # then the Secret and ConfigMap: k8s/SECRETS.md
./k8s/deploy-gke.sh build && ./k8s/deploy-gke.sh apply && ./k8s/deploy-gke.sh rollout
./k8s/deploy-gke.sh domain <your-domain>            # A record -> 136.82.51.33 first; the certificate takes 15-60 min
YARDBIRD_TOKEN=<token> ./k8s/load/scale-demo.sh     # the scaling demonstration, logged to evidence/
```

From then on, merging a pull request deploys it (watch it under **Actions → deploy**).
One-time per project, already needed once: `./k8s/deploy-gke.sh vertex-iam` and
`./k8s/deploy-gke.sh github-iam`.

After the demo: `./k8s/deploy-gke.sh destroy`, and when the project is over,
`gcloud compute addresses delete yardbird-ip --global`.
