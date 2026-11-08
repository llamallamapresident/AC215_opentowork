# Screenshots

Still to capture. Each image goes in this folder under the name below; fill in
the date and commit when it is taken.

| Image | What it shows | Deliverable |
|---|---|---|
| `wandb-run.png` | A `yardbird-recommender` run in W&B (`dwang22-harvard-university/yardbird`): the daily hit-rate curves by ranking method and the summary with the lift, the fit's AUC and `gate/passed` | Training run tracked in W&B |
| `vertex-pipeline.png` | The `yardbird-recommender` run graph in Vertex AI Pipelines: simulate and train, evaluate and gate, publish, all succeeded | ML workflow on Vertex AI |
| `deployed-curl.png` | A terminal: `curl` against the GKE Ingress address, `/health` then `/feed?sort=recommended` with a token, and the JSON that comes back | Deployed service responding to a request |
| `cloud-logging.png` | Logs Explorer with the backend's request lines (`jsonPayload.route`, `status`, `latency_ms`) from the same session | Monitoring |
