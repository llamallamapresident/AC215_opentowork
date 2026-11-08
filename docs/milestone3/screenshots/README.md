# Screenshots

| Image | What it shows | Deliverable |
|---|---|---|
| `vertex-pipeline.png` | The `yardbird-recommender` run `yardbird-recommender-20261108133255` in Vertex AI Pipelines (us-central1, serverless, service account `yardbird-pipelines`): simulate and train, evaluate and gate, and the gate-passed branch with publish, 4/4 steps succeeded in 15 minutes. Parameters on the right: 200 users, 600 events, 30 days, seeds from 7 (8 campuses), min lift 0.1 | ML workflow on Vertex AI |
| `wandb-run.png` | The same run in W&B (`dwang22-harvard-university/yardbird`, run `20yetfyb`): the top-ten hit rate per simulated day for each ranking method. Personalized climbs from 0.06 to about 0.22 while the crowd feed settles near 0.13 and chronological and random stay under 0.1; the oracle (true tastes) is the ceiling near 0.29 | Training run tracked in W&B |
| `wandb-overview.png` | That run's config (git commit `6cf5871`, `where: vertex`, 200 users, 30 days, 8 runs) and the engagement model's fit: AUC 0.7784 against the priors' 0.7743 on 1,500 pairs, the seven learned weights, and the gate's fit check passing | Training run tracked in W&B (reproducibility) |

Captured 8 November 2026 from pipeline image `synthetic:6cf5871`. The numbers
match the committed `synthetic/results/` run exactly: same seeds, same code.

Still to capture once the app is deployed:

| Image | What it shows | Deliverable |
|---|---|---|
| `deployed-curl.png` | A terminal: `curl` against the GKE Ingress address, `/health` then `/feed?sort=recommended` with a token, and the JSON that comes back | Deployed service responding to a request |
| `cloud-logging.png` | Logs Explorer with the backend's request lines (`jsonPayload.route`, `status`, `latency_ms`) from the same session | Monitoring |
