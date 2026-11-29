# Screenshots

Captured 8 November 2026. The pipeline ran image `synthetic:6cf5871`; the app was
deployed to GKE Autopilot (`yardbird`, us-east1) from `milestone3` at `44cc140`,
with the database filled by running the extractor, enricher, embedder and ranker
jobs once by hand (362 events from six sources, 358 classified and embedded).

## Training and the ML workflow

| Image | What it shows | Deliverable |
|---|---|---|
| `vertex-pipeline.png` | The `yardbird-recommender` run `yardbird-recommender-20261108133255` in Vertex AI Pipelines (us-central1, serverless, service account `yardbird-pipelines`): simulate and train, evaluate and gate, and the gate-passed branch with publish, 4/4 steps succeeded in 15 minutes. Parameters on the right: 200 users, 600 events, 30 days, seeds from 7 (8 campuses), min lift 0.1 | ML workflow on Vertex AI |
| `wandb-run.png` | The same run in W&B (`dwang22-harvard-university/yardbird`, run `20yetfyb`): the top-ten hit rate per simulated day for each ranking method. Personalized climbs from 0.06 to about 0.22 while the crowd feed settles near 0.13 and chronological and random stay under 0.1; the oracle (true tastes) is the ceiling near 0.29 | Training run tracked in W&B |
| `wandb-overview.png` | That run's config (git commit `6cf5871`, `where: vertex`, 200 users, 30 days, 8 runs) and the engagement model's fit: AUC 0.7784 against the priors' 0.7743 on 1,500 pairs, the seven learned weights, and the gate's fit check passing | Training run tracked in W&B (reproducibility) |

The pipeline's numbers match the committed `synthetic/results/` run exactly: same
seeds, same code.

## The deployed system

| Image | What it shows | Deliverable |
|---|---|---|
| `deployed-curl.png` | `curl` against the GKE Ingress (`http://136.68.12.116`, since torn down): `GET /health` → ok; a new account's `GET /feed?sort=recommended` → 358 ranked cards, each with its `reason`; `POST /ask` → Gemini's answer (through Vertex AI on GKE, Workload Identity) citing five upcoming AI events | Deployed service responding to a request |
| `cloud-logging.png` | Logs Explorer filtered to the backend container: one structured line per request from the same session (`POST /ask 200 2905ms`, `GET /feed 200 114ms`, `POST /signals 204 77ms`...), one expanded to show `jsonPayload` (`route`, `status`, `latency_ms`, `method`) and `severity` | Monitoring |
| `deployed-app-discover.png` | The web app at the same address: the Discover deck's top card for a new account, with the reason it was placed ("You like academic events") | The running app |
| `deployed-app-scout.png` | AI Recommendations: Scout's pick for that account, marked "Personalized for you", with its one-line reason | The running app |
| `deployed-app-ask.png` | Ask: "Any machine learning talks next week?" answered from the upcoming events, with the event it was based on | The running app |
